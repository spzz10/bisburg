"""Save manager: every read and write of PD2 single-player saves goes through here.

This is the reusable core. The Discord layer (and later a web frontend) talks to
it only through `SaveManager.run(op, args)`, usually over the JSON CLI.

Write rules, enforced in `_commit`, the only function that writes save files:
  * no file is written while the game (Game.exe) is running; a request made while it
    runs can be staged instead and is replayed against the files after the game closes;
  * only *.d2s, pd2_shared.stash and pd2_hc_shared.stash directly in the single-player Save folder (never PD2's
    pd2_shared.compendium, which nothing here reads either; D316.1);
  * the new bytes must re-parse and re-serialise to themselves (size + checksum fixed);
  * every existing file is copied to a backup, and the copy verified, before it is
    replaced; if the backup fails nothing is written;
  * the write is atomic (temp file + rename) and read back.
"""

from __future__ import annotations

import base64
import calendar
import contextlib
import errno

try:
    import fcntl
except (
    ImportError
):  # Windows: the chat editor on a player's own PC (D-owner-2026-12-04-localedit.9)
    fcntl = None
    import msvcrt
import hashlib
import inspect
import json
import os
import random
import re
import stat as statmod
import time
import uuid
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .bits import set_bits
from . import gamecheck, pdblock
from .d2s import (
    D2S_MAGIC,
    DIFFICULTIES,
    VERSION_D2S,
    Character,
    SaveFormatError,
    SharedStash,
    validate_name,
)
from .items import (
    EQUIP_SLOTS,
    FLAG_EAR,
    FLAG_COMPACT,
    FLAG_ETHEREAL,
    FLAG_IDENTIFIED,
    FLAG_RUNEWORD,
    MODE_BELT,
    MODE_EQUIPPED,
    MODE_STORED,
    CUBE_CODE,
    PAGE_CUBE,
    PAGE_NONE,
    PAGE_INVENTORY,
    PAGE_STASH,
    Item,
    ItemParseError,
    build_item,
    compact_raw,
    compact_socketed_gems,
    is_gem_or_rune,
    parse_item,
)
from . import export as exporter
from . import armory as armory_mod
from . import bundle as bundler
from . import find as finder
from . import forge as forger
from . import itemedit
from . import merc as mercmod
from . import patchchanges
from . import mercrank
from . import minmax
from . import sheet as sheetmod
from . import damage as damage_mod
from .images import ImageStore, valid_names
from .skillinfo import skill_info
from .gamedata import (
    breakpoints as gd_breakpoints,
    cube as gd_cube,
    drops as gd_drops,
    fights as gd_fights,
    items as gd_items,
    monsters as gd_monsters,
    skills as gd_skills,
    watch as gd_watch,
    runewords as gd_runewords,
    dropfinder as gd_dropfinder,
    bosspages as gd_bosspages,
    baserank as gd_baserank,
    mappages as gd_mappages,
    skillpages as gd_skillpages,
    mercpages as gd_mercpages,
    areapages as gd_areapages,
    monsterpages as gd_monsterpages,
    monstermods as gd_monstermods,
    statsearch as gd_statsearch,
    basepages as gd_basepages,
    gamble as gd_gamble,
    crafting as gd_crafting,
    blockres as gd_blockres,
    experience as gd_experience,
)
from .gamedata import treasureclasses as gd_tcs
from .gamedata import rollcheck as gd_rollcheck
from .gamedata import bestsources as gd_bestsources
from .gamedata import classpages as gd_classpages
from .gamedata import ladder as gd_ladder
from .gamedata import quests as gd_quests
from .gamedata import affixes as gd_affixes
from .gamedata import affixtable as gd_affixtable
from .gamedata import gemtable as gd_gemtable
from .gamedata import areadrops as gd_areadrops
from .tables import CLASS_CODES, CLASSES, Tables, load_tables
from . import newchar, patchcheck, tablesets
from . import reference as refmod
from .tooltip import clean

STASH_FILE = "pd2_shared.stash"
# Hardcore characters' shared stash: PD2 picks the name by the save's hardcore bit and reads and writes both
# files with the same code, so they have one format (D599.1, brain hardcore-shared-stash-file).
HC_STASH_FILE = "pd2_hc_shared.stash"
STASH_FILES = (STASH_FILE, HC_STASH_FILE)
# Names Windows keeps for itself, refused for a NEW character only (SaveManager._new_char_path)
WINDOWS_NAMES = ("CON", "PRN", "AUX", "NUL")
# The item owner that means the hardcore shared stash, as "shared" means the softcore one (D664.1). A space is
# never in a character name, so it cannot be one.
HC_SHARED = "hc shared"


def stash_owner(owner) -> bool | None:
    """None for a character, False for "shared" (the softcore shared stash), True for "hc shared" (D664.1)."""
    o = " ".join(owner.split()).lower() if isinstance(owner, str) else ""
    return {"shared": False, HC_SHARED: True}.get(o)


def stash_counter_of(t: Tables, st: SharedStash, it: Item) -> tuple[str | None, int]:
    """(counter code, how many) when `it` goes onto a counter of shared stash `st` as PD2's currency tab takes it,
    else (None, 0). Only a plain stored or belt item: nothing socketed, personalized, ethereal, a runeword or an
    ear, and no rolled stats (a magic, rare or corrupted map, a facet), so no roll is ever flattened into a number.
    A legacy rune or gem stack (r01s, gpys...) goes onto its single item's counter."""
    if (
        not st.mapped
        or it.mode not in (MODE_STORED, MODE_BELT)
        or it.children
        or it.personalized
        or it.ear
    ):
        return None, 0
    if it.flag(FLAG_ETHEREAL) or it.flag(FLAG_RUNEWORD) or it.stats:
        return None, 0
    if not (it.compact or (it.quality == 2 and it.flag(FLAG_IDENTIFIED))):
        return None, 0
    code = it.code.strip()
    qty = it.quantity if it.quantity is not None else 1
    if qty < 1:
        return None, 0
    if st.has_counter(code):
        return code, qty
    if (
        (t.is_type(code, "runs") or t.is_type(code, "gsm"))
        and len(code) == 4
        and code.endswith("s")
        and st.has_counter(code[:3])
    ):
        return code[:3], qty
    return None, 0


def _counter_label(t: Tables, code: str) -> str:
    """A counter's item name in plain words (its code when the tables do not name it)."""
    try:
        return " ".join(clean(t.item_name(code)).split()) or code
    except (KeyError, AttributeError):
        return code


BEST_BASE = "best"  # a runeword forge spec's base in a what-if: the best base the character can use (D935.1)
SHARED_TABS = 9  # PD2 shared stash tabs (PD2Smithy); grid per tab = Big Bank Page 1
WRITE_OPS = {
    "create",
    "set_level",
    "set_stats",
    "set_skills",
    "set_gold",
    "set_quests",
    "set_quest_states",
    "set_waypoints",
    "set_progress",
    "item_add",
    "item_remove",
    "item_move",
    "item_copy",
    "clone",
    "restore",
    "stash_gold",
    "stash_currency",
    "stash_counters",
    "import_character",
    "set_mercenary",
    "merc_equip",
    "merc_unequip",
    "forge_item",
    "item_edit",
    "equip_item",
    "import_file",
    "minmax_apply",
    "new_character",
    "fix_socketed_gems",
    "respec",
    "stash_take",
    "revive_character",
    "corpse_take",
    "items_move_all",
    "items_remove_all",
    "take_file_name",
    "set_hardcore",
    "stash_put",
}
# Read-only game-data lookups (pd2save.gamedata): tables only, no save file is opened.
GAME_DATA_OPS = (
    "game_item",
    "game_set",
    "cube_recipes",
    "skill_values",
    "monster_info",
    "area_info",
    "drop_chance",
    "breakpoints",
)
# For the bot's online item-find watch list (DECISIONS 54): tables only, like the game-data ops.
WATCH_OPS = ("rune_list", "watch_resolve")
READ_OPS = {
    "status",
    "list",
    "show",
    "quest_reward_preview",
    "respec_preview",
    "items",
    "stash",
    "backups",
    "staged",
    "item_codes",
    "item_images",
    "skill_icons",
    "find",
    "skill_info",
    "export",
    "import_preview",
    "import_file_preview",
    "link_card",
    "forge_options",
    "forge_preview",
    "item_edit_preview",
    "sheet",
    "whatif",
    "merc_sheet",
    "merc_whatif",
    "merc_rank",
    "simulate",
    "damage_targets",
    "minmax_options",
    "minmax_plan",
    "review",
    "upgrades",
    "fight_card",
    *GAME_DATA_OPS,
    *WATCH_OPS,
    "runewords",
    "drop_index",
    "drop_find",
    "drop_source",
    "drop_area",
    "drop_corrupted",
    "drop_rank",
    "base_rank",
    "fight_index",
    "fight_page",
    "map_index",
    "map_page",
    "bp_reference",
    "cube_reference",
    "corruption_reference",
    "patch_status",
    "patch_report",
    "tables_list",
    "affix_index",
    "affix_lookup",
    "affix_search",
    "affix_table",
    "gem_table",
    "skill_index",
    "skill_page",
    "merc_index",
    "merc_page",
    "class_page",  # the class pages (D1086.1)
    "ladder_only",  # the ladder-only page (D1095.1)
    "best_places",  # the uniques and sets indexes' best place (D1174.1)
    "quest_rewards",  # the quest rewards page (D1113.1)
    "patch_changes",  # the Patch changes page (D994.2)
    "area_index",
    "area_page",  # the area pages (D990.1)
    "monster_index",
    "monster_page",  # the monster pages (D1223.1)
    "monster_mods",  # the monster modifiers page (D1256.1)
    "stat_index",  # the stat search (D992.1)
    "base_index",
    "base_page",  # the item base pages (D991.1)
    "gamble_index",
    "gamble_odds",  # the gambling odds page (D1023.5)
    "gamble_item",  # an item page's every way to get it (D1076.2)
    "gamble_rank",  # the gambling page's levels ranked for an item (D1139.1)
    "craft_index",
    "craft_calc",  # the crafting calculator (D1108.1)
    "tc_index",  # the treasure class explorer (D1110.1)
    "blockres_index",
    "blockres_calc",  # the block and resistance calculator (D1118.1)
    "roll_index",
    "roll_check",  # the roll checker (D1189.1)
    "experience_index",
    "experience_calc",  # the experience page (D1224.1)
    "drop_plan",
}  # the farming planner (D1115.1)
# The damage line kinds (pd2save.damage) of a weapon attack: a link card names IAS for them, else FCR (D907.2).
CARD_ATTACK_KINDS = frozenset({"weapon skill", "attack", "throw", "kick", "shield hit"})
# The owner's "Update for new patch" (D293.1): table sets and check runs, never a save file. Not staged,
# not gated by writes_enabled or the running game (nothing they touch is a save).
TABLE_OPS = {"patch_update", "tables_use", "patch_filed"}
MAPPING_NOTE = (
    "Judged for mapping and farming: each Hell resistance counts up to the base maximum of "
    f"{sheetmod.BASE_MAX_RES} (PD2's resist pass); a raised maximum is for a boss's big hits, so nothing "
    "that gives up damage or speed for one is proposed (D848.1, D861.1)."
)
ONLINE_PLAN_NOTE = (
    "An online (armory) character: a plan only. Nothing here can change it, and there is "
    "nothing to apply; the player makes the changes in the game. Its personal stash and cube "
    "are not in the armory, so jewels kept there are not considered."
)
EXPORT_FORMATS = ("d2s", "json", "zip")
# Where items from a stash the receiver will not have (PD2 shared stash, PlugY pages) go, in this order.
CARRY_PLACES = ("stash", "cube", "inventory")
MINMAX_MAX_STEPS = (
    60  # a min-max plan's steps: worn items, charms and the mercenary's items (D307.4)
)
MAX_EXPORT_BYTES = (
    1024 * 1024
)  # a .d2s is a few KB; the reply limit on the far side is 4 MB
QUEUE_OPS = {"apply_staged", "unstage"}
NOTHING_BACK = (
    "nothing to put back: "  # an Undo whose files the change made or are gone since
)


class Refused(Exception):
    """A request the rules do not allow (game running, bad path, bad input...)."""


class GameRunning(Refused):
    pass


class PartlyWritten(Refused):
    """A write that failed part-way and could not put every file back: `files` (save file names) still hold the
    new data, or were left unsure; `backup` is the press's backup, which holds each of them as it was before."""

    def __init__(self, backup: str, files: list[str], cause: BaseException):
        self.backup, self.files, self.cause = backup, list(files), cause
        why = getattr(cause, "strerror", None) or str(
            cause
        )  # "Permission denied", never a path
        super().__init__(
            f"{', '.join(self.files)} kept the new change and could not be put back as it was ({why}); "
            "the other files of this change are as before. Press Undo, or Put back this change from "
            "Backups, once the file is free."
        )


def _locked(e: OSError) -> bool:
    """A file another program holds for a moment (antivirus, OneDrive, a backup tool): worth trying again."""
    return (
        isinstance(e, PermissionError)
        or getattr(e, "winerror", None) in (5, 32, 33)
        or e.errno == errno.EBUSY
    )


RETRY_WAITS = (0.05, 0.1, 0.2, 0.4)  # 5 tries, at most 0.75 s, under the save lock


def default_paths(home: Path | None = None) -> dict:
    home = home or Path.home()
    game = home / "Games/project-diablo-2/drive_c/Program Files (x86)/Diablo II"
    return {
        "save_dir": str(game / "Save"),
        "game_dir": str(game),
        "data_dir": str(home / ".local/share/pd2save"),
        # Real saves stay read-only until the owner turns this on in config.json.
        "writes_enabled": False,
    }


def load_config(path: Path | None = None) -> dict:
    cfg = default_paths()
    p = path or Path.home() / ".config/pd2save/config.json"
    if p.exists():
        cfg.update(json.loads(p.read_text()))
    return cfg


def game_running_proc() -> bool:
    """True if a Diablo II Game.exe is running (Wine shows the Windows path in cmdline)."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").lower()
        except OSError:
            continue
        if b"game.exe" in cmd and b"pd2save" not in cmd:
            return True
    return False


def _bool(v, name: str) -> bool:
    """Only real booleans: a JSON string like "false" must never count as true."""
    if not isinstance(v, bool):
        raise Refused(f"{name} must be true or false")
    return v


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _group_of(meta: dict | None) -> str | None:
    """The press a backup's meta.json names (SaveManager.group), None for one made outside a press, before groups
    were kept, or with a damaged meta.json."""
    g = (meta or {}).get("group")
    return g if isinstance(g, str) and g else None


def item_key(it: Item) -> str:
    """Stable id of an item: its bytes with the position fields zeroed, plus children. A socketed gem or rune
    counts in its compact form, so writing it compact, or the game piling its mods up in a full one, does not
    change the key (D-owner-2026-12-04-socketed-runes-compact.4)."""
    raw = bytearray(it.raw)
    set_bits(raw, 58, 18, 0)  # mode, location, x, y, page
    h = hashlib.sha1(bytes(raw))
    for c in it.children:
        h.update(compact_raw(c) if c.gem else c.to_bytes())
    return h.hexdigest()[:12]


def item_keys(items: list[Item]) -> list[str]:
    """Keys for a whole list; identical items (two El runes) get -2, -3... in list order."""
    seen: dict[str, int] = {}
    out = []
    for it in items:
        k = item_key(it)
        seen[k] = seen.get(k, 0) + 1
        out.append(k if seen[k] == 1 else f"{k}-{seen[k]}")
    return out


@dataclass
class Container:
    """Where an item goes: mode/page/location triple + the grid it lives on."""

    mode: int
    page: int
    location: int
    in_stash_file: bool
    label: str


FILL_MAX = (
    200  # item_add fill: copies at most (a belt of 16 and a full 10x4 inventory are 56)
)


def parse_where(where: str) -> Container:
    w = (where or "inventory").strip().lower()
    if w in ("inventory", "inv"):
        return Container(MODE_STORED, PAGE_INVENTORY, 0, False, "inventory")
    if w in ("stash", "personal", "personal stash"):
        return Container(MODE_STORED, PAGE_STASH, 0, False, "stash")
    if w == "cube":
        return Container(MODE_STORED, PAGE_CUBE, 0, False, "cube")
    if (
        w == "belt"
    ):  # the potion slots, as the game writes them: mode 2, x = slot, page 0 (D444.3)
        return Container(MODE_BELT, PAGE_NONE, 0, False, "belt")
    if w.startswith("shared"):
        tab = w.replace("shared", "").strip(" :#-") or "1"
        if not tab.isdigit() or not 1 <= int(tab) <= SHARED_TABS:
            raise Refused(f"shared stash tab must be 1-{SHARED_TABS}")
        return Container(MODE_STORED, PAGE_STASH, int(tab), True, f"shared tab {tab}")
    raise Refused(
        f"unknown place {where!r} (inventory, belt, stash, cube, shared:<1-{SHARED_TABS}>)"
    )


# a place of the wrong kind for its owner (a shared tab on a character, and the other way)
_WRONG_KIND = "shared-stash tabs are only in the shared stash; inventory/belt/stash/cube only on a character"


def parse_places(where: str) -> list[Container]:
    """One place, or several separated by commas ("shared:1,shared:2"): an item goes to the first with room."""
    return [
        parse_where(w) for w in str(where or "inventory").split(",") if w.strip()
    ] or [parse_where("inventory")]


def _want(**checks) -> None:
    """Refuse an argument of the wrong JSON type (bool is not an int here)."""
    for name, (value, types) in checks.items():
        types = types if isinstance(types, tuple) else (types,)
        if (isinstance(value, bool) and bool not in types) or not isinstance(
            value, types
        ):
            raise Refused(f"{name} has the wrong type")
        if isinstance(value, str) and len(value) > 200:
            raise Refused(f"{name} is too long")


_POOLS_BY_STAT = {
    "vitality": (
        ("maxhp", "hitpoints", "LifePerVitality", "life"),
        ("maxstamina", "stamina", "StaminaPerVitality", "stamina"),
    ),
    "energy": (("maxmana", "mana", "ManaPerMagic", "mana"),),
}


def attr_pools(
    ch: Character, stat: str, old: int, new: int, skip: frozenset | set = frozenset()
) -> None:
    """Move max life/stamina (vitality) or max mana (energy) by what the game's stat points give per point
    (CharStats LifePerVitality, StaminaPerVitality, ManaPerMagic; raw values are << 6), for `stat` going old -> new.
    A raise lifts the current value by the same amount and never lowers it (gear can put it above the base max).
    A lowering never takes a max below 1 << 6 and caps the current value at the new max. A max or current value
    named in `skip` is left alone, the other one of that pool still moves. Strength and dexterity move nothing.
    Raises Refused if a new max would not fit the save."""
    if new == old:
        return
    cs = ch.tables.charstat(ch.class_id)
    for mx, now, col, word in _POOLS_BY_STAT.get(stat, ()):
        delta = ((new - old) * int(cs.get(col, "0") or 0)) << 6
        if not delta:
            continue
        sdef = ch.tables.stat(mx)
        raw = ch._raw(mx)
        if mx not in skip:
            raw = max(raw + delta, 1 << 6)
            if raw >= (1 << sdef.csv_bits):
                top = ((1 << sdef.csv_bits) - 1) >> sdef.val_shift
                raise Refused(
                    f"{stat.capitalize()} {new} would give more max {word} than a save can hold ({top:,})"
                )
            ch._set_raw(mx, raw)
        if now not in skip:
            cur = ch._raw(now)
            if delta > 0:
                cur = max(
                    cur, min(cur + delta, (1 << ch.tables.stat(now).csv_bits) - 1)
                )
            else:
                cur = min(cur, raw)
            ch._set_raw(now, cur)


class SaveManager:
    def __init__(
        self,
        save_dir: str | Path,
        game_dir: str | Path | None,
        data_dir: str | Path,
        tables: Tables | None = None,
        game_running: Callable[[], bool] = game_running_proc,
        clock: Callable[[], float] = time.time,
        writes_enabled: bool = True,
        checks_dir: str | Path | None = None,
        durable: bool = True,
        backup_dir: str | Path | None = None,
        prior_backups: frozenset[str] = frozenset(),
    ):
        self.writes_enabled = writes_enabled
        # Writes and backups flushed to disk before they count. False only for a throwaway copy of a Save folder
        # (localedit.rehearse): the same temp file, swap, read-back check and validation, without the flushes.
        self.durable = durable
        self._lock_depth = 0
        self.save_dir = Path(save_dir).resolve()
        self.game_dir = Path(game_dir) if game_dir else None
        self.data_dir = Path(data_dir)
        # one folder of backups per Save folder (localedit.app._backups_for); data_dir/backups by default
        self.backup_dir = (
            Path(backup_dir) if backup_dir is not None else self.data_dir / "backups"
        )
        self.queue_file = self.data_dir / "staged.json"
        self.template_dir = self.data_dir / "templates"
        # pd2save with its tests, for the patch check's suite run (deploy/savehost/install.sh, D293.3)
        self.checks_dir = Path(checks_dir) if checks_dir else self.data_dir / "checks"
        self._tables = tables
        self.game_running = game_running
        self.clock = clock
        self.sleep = (
            time.sleep
        )  # the wait between tries on a briefly locked file; tests replace it
        # The caller's press (one Do it, Undo or Put back): every backup made while it is set shares it, so the
        # Backups list shows the press as one row and putting it back returns every file it wrote.
        self.group: str | None = None
        self._gone: tuple | None = (
            None  # _held() and gone_files(): what each was worked out on, and its answer
        )
        # On a throwaway copy (localedit.rehearse): the save file names, lower-cased, the real folder's backups hold,
        # so a preview refuses a name Do it would refuse. For the name check only, never Backups or gone_files.
        self._prior_backups = frozenset(prior_backups)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_config(cls, cfg: dict | None = None) -> "SaveManager":
        cfg = cfg or load_config()
        return cls(
            cfg["save_dir"],
            cfg.get("game_dir"),
            cfg["data_dir"],
            writes_enabled=cfg.get("writes_enabled", False) is True,
            checks_dir=cfg.get("checks_dir"),
        )

    # ------------------------------------------------------------ tables
    @property
    def tables(self) -> Tables:
        if self._tables is None:
            # The pinned set, not the install's newest: a patch switches only after its checks (D293.1).
            try:
                tdir = tablesets.resolve(self.data_dir / "tables", self.game_dir)
            except FileNotFoundError as e:
                raise Refused(
                    "no game_dir configured to load PD2 tables from"
                    if not self.game_dir
                    else str(e)
                ) from e
            self._tables = load_tables(tdir)
        return self._tables

    # ------------------------------------------------------------ paths
    def _confine(self, path: Path) -> Path:
        p = path.resolve()
        if p.parent != self.save_dir:
            raise Refused(
                "only files directly in the single-player Save folder can be written"
            )
        if not (p.suffix.lower() == ".d2s" or p.name in STASH_FILES):
            raise Refused(f"refusing to write {p.name}: not a .d2s or a shared stash")
        if p.is_symlink():
            raise Refused(f"refusing to write through a symlink: {p.name}")
        return p

    def _char_path(self, name: str, must_exist: bool = True) -> Path:
        validate_name(name)
        for f in self.save_dir.glob("*.d2s"):
            if f.stem.lower() == name.lower():
                return f
        if must_exist:
            raise Refused(f"no single-player character named {name!r}")
        return self.save_dir / f"{name}.d2s"

    def _new_char_path(self, name: str) -> Path:
        """Where a NEW character `name` is written, or Refused: the one rule clone, new_character and create share.
        The Windows names are refused here, not in validate_name: a save already called so must still open."""
        # a .d2s of that name in any letter case, when there is one
        dst = self._char_path(name, must_exist=False)
        if name.upper() in WINDOWS_NAMES:
            raise Refused(f"{name} is a name Windows keeps for itself: pick another")
        want = f"{name}.d2s".lower()
        here = any(f.name.lower() == want for f in self.save_dir.iterdir())
        if here or dst.exists() or dst.is_symlink():
            raise Refused(f"a character named {name} is already in this folder")
        # Backups would list that deleted one's copies, and put them back, over this one
        if self.has_backups(want):
            raise Refused(
                f"BISburg keeps copies of a character called {name} that is no "
                "longer in the Save folder: pick another name, or bring that one back "
                "from its Backups"
            )
        return dst

    def _names_not_free(self) -> set[str]:
        """Names an automatically named new character avoids: the folder's characters, those BISburg keeps copies
        of (its own and, on a throwaway copy, the real folder's) and the names Windows keeps for itself."""
        names = {f.stem for f in self.save_dir.glob("*.d2s")}
        names.update(
            k[:-4] for k in (*self._held(), *self._prior_backups) if k.endswith(".d2s")
        )
        return names | set(WINDOWS_NAMES)

    def _stash_path(self, hardcore: bool = False) -> Path:
        return self.save_dir / (HC_STASH_FILE if hardcore else STASH_FILE)

    def load_char(self, name: str) -> tuple[Path, Character]:
        p = self._char_path(name)
        try:
            return p, Character.parse(p.read_bytes(), self.tables)
        except (SaveFormatError, ItemParseError, EOFError) as e:
            raise Refused(
                f"{p.name} does not parse with the installed PD2 tables "
                f"(older season?): {e}"
            ) from e

    def load_stash(self, hardcore: bool = False) -> tuple[Path, SharedStash]:
        """The softcore shared stash, or with `hardcore` the hardcore characters' one (D599.1)."""
        p = self._stash_path(hardcore)
        kind = "hardcore shared stash" if hardcore else "shared stash"
        if not p.exists():
            raise Refused(
                f"no {kind} file ({p.name}) yet; open the game once"
                + (" with a hardcore character" if hardcore else "")
            )
        try:
            return p, SharedStash.parse(p.read_bytes(), self.tables)
        except (SaveFormatError, ItemParseError, EOFError) as e:
            raise Refused(
                f"{kind} does not parse with the installed PD2 tables: {e}"
            ) from e

    # ------------------------------------------------------------ character summary
    def _stash_gold_view(self, hardcore: bool = False) -> tuple[int | None, str | None]:
        """A character's stash gold as PD2 loads it: its shared stash's gold (pd2_hc_shared.stash's for a
        hardcore one, D599.4), or 0 when there is no such file (D522.1, D598.1). None, with the reason,
        when it cannot be read."""
        p = self._stash_path(hardcore)
        if not p.exists():
            return (
                0,
                f"no {'hardcore ' if hardcore else ''}shared stash file ({p.name}): PD2 loads 0",
            )
        try:
            st = self.load_stash(hardcore)[1]
        except Refused as e:
            return None, str(e)
        if st.gold is None:
            return (
                None,
                f"shared stash format {st.version} is not mapped, its gold is not read",
            )
        return st.gold, None

    def _account_stats_view(self, hardcore: bool = False) -> dict:
        """The account totals PD2's .accountstats shows for a character: the 'st' block of its shared stash
        (pd2_hc_shared.stash for a hardcore one), read only (D605.1). With no such file the game starts them
        from 0 and keeps nothing yet, so they are shown as absent, never as zeros (D605.2)."""
        p = self._stash_path(hardcore)
        mode = "hardcore" if hardcore else "softcore"
        out: dict = {
            "scope": f"account-wide: every {mode} character of this Save folder",
            "file": p.name,
            "present": False,
            "stats": None,
        }
        if not p.exists():
            out["note"] = (
                f"no {mode} shared stash file ({p.name}): no account totals kept yet"
            )
            return out
        try:
            out["stats"], out["st_tail"] = pdblock.account_stats(p.read_bytes()[:0x50])
        except (OSError, pdblock.PdBlockError) as e:
            out["note"] = f"{p.name}: account totals not read ({e})"
            return out
        out["present"] = True
        return out

    def _char_summary(self, ch: Character, stash: dict | None = None) -> dict:
        """ch.summary() with the stash gold PD2 shows for it, not the .d2s goldbank, which PD2 ignores and
        saves as 0 (D598.1): the softcore shared stash's, or a hardcore character's pd2_hc_shared.stash's
        (D599.4). `stash` ({hardcore: view}) lets op_list read each shared stash once for every character."""
        out = ch.summary()
        hc = ch.hardcore
        if stash is not None and hc not in stash:
            stash[hc] = self._stash_gold_view(hc)
        gold, note = stash[hc] if stash is not None else self._stash_gold_view(hc)
        out["stash_gold"] = gold
        if note:
            out["stash_gold_note"] = note
        return out

    # ------------------------------------------------------------ the one writer
    @contextlib.contextmanager
    def _lock(self):
        """One writer at a time across processes (flock); re-entrant inside one manager."""
        if self._lock_depth:
            self._lock_depth += 1
            try:
                yield
            finally:
                self._lock_depth -= 1
            return
        with open(self.data_dir / "lock", "w") as f:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)
            else:
                msvcrt.locking(
                    f.fileno(), msvcrt.LK_LOCK, 1
                )  # retries for 10 s, then raises OSError
            self._lock_depth = 1
            try:
                yield
            finally:
                self._lock_depth = 0
                if fcntl:
                    fcntl.flock(f, fcntl.LOCK_UN)
                else:
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def _validate(self, path: Path, data: bytes) -> None:
        try:
            if path.name in STASH_FILES:
                stash = SharedStash.parse(data, self.tables)
                again = stash.to_bytes()
                problems = gamecheck.stash_problems(stash, self.tables)
            else:
                too_big = gamecheck.file_size_problems(data)
                if too_big:
                    raise Refused(
                        f"{path.name} not written, the game would not load it: {too_big[0]}"
                    )
                ch = Character.parse(data, self.tables)
                if ch.name.lower() != path.stem.lower():
                    raise Refused(
                        f"character name {ch.name!r} must match file name {path.stem!r}"
                    )
                again = ch.to_bytes()
                problems = gamecheck.character_problems(ch, self.tables)
        except (SaveFormatError, ItemParseError, EOFError, IndexError, ValueError) as e:
            raise Refused(
                f"{path.name} not written: it does not open with the installed PD2 tables ({e})"
            ) from e
        if again != data:
            raise Refused(
                f"{path.name}: new data does not re-serialise to itself; not written"
            )
        if problems:  # what the game would refuse ("bad inventory data"): never written (owner 2026-11-21)
            raise Refused(
                f"{path.name} not written, the game would not load it: "
                + "; ".join(problems[:4])
                + (f" (and {len(problems) - 4} more)" if len(problems) > 4 else "")
            )

    def _compact_fillers(self, path: Path, data: bytes) -> tuple[bytes, int]:
        """`data` with every gem and rune in a socket written compact (items.compact_socketed_gems), and how
        many changed. Run on every write, so a save the tool writes never holds a socketed gem or rune with a
        stat list the game would add its mods to again at each load (D-owner-2026-12-04-socketed-runes-compact.2).
        Data that does not parse is returned as it is, for _validate to refuse."""
        try:
            if path.name in STASH_FILES:
                st = SharedStash.parse(data, self.tables)
                n = compact_socketed_gems(self.tables, st.items.items)
                return (st.to_bytes() if n else data), n
            ch = Character.parse(data, self.tables)
            n = compact_socketed_gems(self.tables, ch.items.items)
            if ch.merc_items is not None:
                m = compact_socketed_gems(self.tables, ch.merc_items.items)
                if m:
                    ch.set_merc_items(ch.merc_items.items)
                n += m
            tail = list(ch.corpses.items if ch.corpses else []) + (
                [ch.golem_item] if ch.golem_item is not None else []
            )
            if any(
                not child.compact and is_gem_or_rune(self.tables, child)
                for it in tail
                for child in it.children
            ):
                tail_n = 0

                def _compact_one(it: Item) -> None:
                    nonlocal tail_n
                    tail_n += compact_socketed_gems(self.tables, [it])

                ch.rewrite_tail_items(_compact_one)
                n += tail_n
            return (ch.to_bytes() if n else data), n
        except (SaveFormatError, ItemParseError, EOFError, IndexError, ValueError):
            return data, 0

    def _backup(self, paths: list[Path], op: str, args: dict) -> str:
        now = self.clock()
        stamp = (
            time.strftime("%Y%m%d-%H%M%S", time.gmtime(now))
            + f".{int(now * 1e6) % 1000000:06d}"
        )
        bid = f"{stamp}-{uuid.uuid4().hex[:4]}-{op}"  # sorts by time
        bdir = self.backup_dir / bid
        bdir.mkdir(parents=True)
        files = {}
        for p in paths:
            if not p.exists():
                continue
            src = p.read_bytes()
            dst = bdir / p.name
            dst.write_bytes(src)
            if self.durable:
                with open(dst, "rb+") as f:
                    os.fsync(f.fileno())
            if dst.read_bytes() != src:
                raise Refused(f"backup of {p.name} did not verify; nothing written")
            files[p.name] = _sha(src)
        info = {"op": op, "args": args, "time": self.clock(), "files": files}
        if self.group:
            info["group"] = self.group
        meta = json.dumps(info, indent=1).encode("utf-8")
        tmp = bdir / ".meta.json.tmp"
        with open(tmp, "wb") as f:
            f.write(meta)
            f.flush()
            if self.durable:
                os.fsync(f.fileno())
        os.replace(tmp, bdir / "meta.json")
        return bid

    def _retry(self, fn: Callable[[], None]) -> None:
        """fn(), tried again a few times while another program holds the file; any other error at once."""
        for wait in (*RETRY_WAITS, None):
            try:
                return fn()
            except OSError as e:
                if wait is None or not _locked(e):
                    raise
            self.sleep(wait)

    def _put_file(self, p: Path, data: bytes) -> None:
        """`data` into `p` whole or not at all: a temp file beside it, flushed to disk (`durable`), then swapped in."""
        tmp = p.with_name(f".{p.name}.pd2save-tmp")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            if self.durable:
                os.fsync(f.fileno())
        try:
            self._retry(lambda: os.replace(tmp, p))
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise

    def _commit(self, writes: list[tuple[Path, bytes]], op: str, args: dict) -> dict:
        """The only place save files are written."""
        with self._lock():
            if not self.writes_enabled:
                raise Refused(
                    "writes are switched off on this machine (read-only mode)"
                )
            if self.game_running():
                raise GameRunning(
                    "the game is running; close Diablo II, then press again (nothing was written)"
                )
            paths = [self._confine(p) for p, _ in writes]
            if len({str(p).lower() for p in paths}) != len(paths):
                raise Refused("cannot write the same save file twice in one change")
            writes = [(p, self._compact_fillers(p, data)[0]) for p, data in writes]
            for p, (_, data) in zip(paths, writes):
                self._validate(p, data)
            for p in paths:
                if p.exists() and not (p.stat().st_mode & statmod.S_IWRITE):
                    raise PermissionError(
                        errno.EACCES, "Save file is marked read-only", str(p)
                    )
            bid = self._backup(paths, op, args)  # raises -> nothing written
            done: list[Path] = []
            try:
                for p, (_, data) in zip(paths, writes):
                    self._put_file(p, data)
                    done.append(p)
                    if p.read_bytes() != data:
                        raise Refused(f"{p.name} read back differently after writing")
                    self._validate(p, p.read_bytes())
            except Exception as e:
                for p in paths:  # a locked temp file never stops the putting back
                    with contextlib.suppress(OSError):
                        p.with_name(f".{p.name}.pd2save-tmp").unlink(missing_ok=True)
                stuck: list[str] = []
                for p in reversed(
                    done
                ):  # put back what we already replaced, each file on its own
                    b = self.backup_dir / bid / p.name
                    try:
                        if b.exists():
                            self._put_file(p, b.read_bytes())
                        else:  # this press made the file
                            self._retry(lambda p=p: p.unlink(missing_ok=True))
                    except Exception:
                        stuck.append(p.name)
                if not stuck:
                    raise
                raise PartlyWritten(bid, stuck, cause=e) from e
            return {"backup": bid, "files": [p.name for p in paths]}

    # ------------------------------------------------------------ dispatcher
    def run(
        self, op: str, args: dict | None = None, stage_if_running: bool = False
    ) -> dict:
        args = dict(args or {})
        try:
            return self._run(op, args, stage_if_running)
        except (
            ValueError
        ) as e:  # bad input from the caller (name, level, stat value...)
            raise Refused(str(e)) from e

    def _run(self, op: str, args: dict, stage_if_running: bool) -> dict:
        if op in READ_OPS or op in TABLE_OPS:
            return self._call(op, args)
        if op not in WRITE_OPS and op not in QUEUE_OPS:
            raise Refused(f"unknown operation {op!r}")
        if op != "unstage" and not self.writes_enabled:
            raise Refused("writes are switched off on this machine (read-only mode)")
        # The lock covers load + change + write, so two requests can never overwrite
        # each other's result (a move between two files could otherwise lose the item).
        with self._lock():
            if op in WRITE_OPS and self.game_running():
                if not stage_if_running:
                    raise GameRunning(
                        "the game is running; close Diablo II, then press again"
                    )
                return self._stage(op, args)
            return self._call(op, args)

    def _bind(self, op: str, args: dict):
        fn = getattr(self, "op_" + op)
        try:
            inspect.signature(fn).bind(**args)
        except TypeError as e:
            raise Refused(f"bad arguments for {op}: {e}") from e
        return fn

    def _call(self, op: str, args: dict) -> dict:
        return self._bind(op, args)(**args)

    # ------------------------------------------------------------ staging
    def _read_queue(self) -> list[dict]:
        if self.queue_file.exists():
            return json.loads(self.queue_file.read_text())
        return []

    def _write_queue(self, q: list[dict]) -> None:
        tmp = self.queue_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(q, indent=1))
        os.replace(tmp, self.queue_file)

    def _stage(self, op: str, args: dict) -> dict:
        if op not in WRITE_OPS:
            raise Refused(f"{op} cannot be staged")
        self._bind(op, args)  # a request that can never run must not block the queue
        if (
            op == "item_edit"
        ):  # nor one the item does not allow (checked now on the files as they are)
            pre = self.op_item_edit_preview(**args)
            if not pre["changes"]:
                raise Refused("nothing to change: the item already is like that")
        if op == "minmax_apply":
            self._minmax_apply(**args, write=False)
        with self._lock():
            q = self._read_queue()
            entry = {
                "id": uuid.uuid4().hex[:8],
                "op": op,
                "args": args,
                "time": self.clock(),
            }
            q.append(entry)
            self._write_queue(q)
        return {"staged": True, "entry": entry, "pending": len(q)}

    def op_staged(self) -> dict:
        return {"pending": self._read_queue(), "game_running": self.game_running()}

    def op_unstage(self, id: str | None = None, all: bool = False) -> dict:
        if id is None and _bool(all, "all") is not True:
            raise Refused("give the id of the staged change to drop, or all=true")
        with self._lock():
            q = self._read_queue()
            keep = [] if id is None else [e for e in q if e["id"] != id]
            if id is not None and len(keep) == len(q):
                raise Refused(f"no staged change with id {id!r}")
            self._write_queue(keep)
        return {"removed": len(q) - len(keep), "pending": len(keep)}

    def op_apply_staged(self) -> dict:
        """Replay staged changes, oldest first, against the files as they are now.

        Runs under the lock (taken by run), so two replays cannot apply an entry twice.
        Each entry is removed from the queue right after its write; it stops at the
        first failure and keeps that entry and the later ones queued.
        """
        with self._lock():
            if self.game_running():
                raise GameRunning("the game is still running; staged changes wait")
            results = []
            for entry in list(self._read_queue()):
                try:
                    if entry["op"] not in WRITE_OPS:
                        raise Refused(f"{entry['op']} cannot be staged")
                    res = self._call(entry["op"], entry["args"])
                    results.append(
                        {
                            "id": entry["id"],
                            "op": entry["op"],
                            "ok": True,
                            "result": res,
                        }
                    )
                except Exception as e:
                    results.append(
                        {
                            "id": entry["id"],
                            "op": entry["op"],
                            "ok": False,
                            "error": str(e),
                        }
                    )
                    break
                self._write_queue(
                    [e for e in self._read_queue() if e["id"] != entry["id"]]
                )
            return {
                "applied": [r for r in results if r["ok"]],
                "failed": [r for r in results if not r["ok"]],
                "pending": len(self._read_queue()),
            }

    # ------------------------------------------------------------ reads
    def op_status(self) -> dict:
        t = self.tables
        return {
            "game_running": self.game_running(),
            "save_dir": str(self.save_dir),
            "tables": t.source,
            "staged": len(self._read_queue()),
            "writes_enabled": self.writes_enabled,
        }

    # ------------------------------------------------------------ new patch (D293.1)
    def _need_game_dir(self) -> Path:
        if not self.game_dir:
            raise Refused("no game_dir configured")
        return self.game_dir

    def op_patch_status(self, remote: dict | None = None) -> dict:
        """Is the tool on the installed PD2 build, and is the install on the live one? `remote` is the
        launcher manifest the web service fetched ({"checksum": [...], "last_modified": str})."""
        if remote is not None and not isinstance(remote, dict):
            raise Refused("remote must be an object")
        self.tables  # pins the set in use on the very first load
        try:
            return patchcheck.status(self._need_game_dir(), self.data_dir, remote)
        except FileNotFoundError as e:
            raise Refused(str(e)) from e

    def op_patch_update(self, public: dict | None = None) -> dict:
        """The owner's button: start one check run in its own process (pd2save/patchcheck.py). It never
        writes a save; the new tables are used only once every check passes."""
        self._need_game_dir()
        if self.game_running():  # the save host is the owner's gaming PC: ~10 minutes of CPU never while he plays (D293.9)
            raise GameRunning(
                "the game is running: close it first, the patch check uses the CPU for about ten minutes"
            )
        self.tables
        return patchcheck.start(
            self.save_dir, self.game_dir, self.data_dir, self.checks_dir, public
        )

    def op_patch_report(self, run: str | None = None, full: bool = False) -> dict:
        try:
            return patchcheck.report(self.data_dir, run, _bool(full, "full"))
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_patch_filed(self, filed: dict) -> dict:
        try:
            return patchcheck.mark_filed(self.data_dir, filed)
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_tables_list(self) -> dict:
        sets = tablesets.TableSets(self.data_dir / "tables")
        return {"active": sets.active(), "sets": sets.list()}

    def op_tables_use(self, fingerprint: str) -> dict:
        """Switch the bot and the web page to another table set: one used before, or one whose patch
        check passed. The next request loads it (each request is its own process on the save host)."""
        _want(fingerprint=(fingerprint, str))
        sets = tablesets.TableSets(self.data_dir / "tables")
        try:
            sets.use(fingerprint, "owner switched on the owner page")
        except tablesets.TableSetError as e:
            raise Refused(str(e)) from e
        self._tables = None
        return {"active": sets.active(), "sets": sets.list()}

    def op_list(self, show: str | None = None) -> dict:
        """`show`: a listed character's name, whose `show` (section all) comes back as `shown` in the same
        read, so a page that names its character needs one worker, not two (D930.1). A name not in the list,
        or one that does not open, adds nothing: the page asks for it on its own, as before."""
        chars = []
        sgold: dict = {}  # each shared stash's gold, read once (D599.4)
        for f in sorted(self.save_dir.glob("*.d2s"), key=lambda p: p.stem.lower()):
            entry = {"file": f.name, "modified": int(f.stat().st_mtime)}
            try:
                ch = Character.parse(f.read_bytes(), self.tables)
                entry.update(self._char_summary(ch, sgold))
                entry["editable"] = True
                if ch.name.lower() != f.stem.lower():
                    entry["editable"] = False
                    entry["renamed"] = (
                        True  # take_file_name writes the file's name into it
                    )
                    entry["error"] = (
                        f"name inside the file is {ch.name!r}, file is {f.stem!r}"
                    )
            except Exception as e:
                entry.update(
                    {
                        "name": f.stem,
                        "editable": False,
                        "error": f"does not parse with the installed (current season) "
                        f"tables: {e}",
                    }
                )
            chars.append(entry)
        stash = None
        try:
            stash = self.load_stash()[1].summary()
        except Refused as e:
            stash = {"error": str(e)}
        out = {"characters": chars, "shared_stash": stash}
        if self._stash_path(
            hardcore=True
        ).exists():  # only once a hardcore character has been played (D599.2)
            try:
                out["hardcore_shared_stash"] = self.load_stash(hardcore=True)[
                    1
                ].summary()
            except Refused as e:
                out["hardcore_shared_stash"] = {"error": str(e)}
        if isinstance(show, str) and any(
            c.get("name") == show and c.get("editable") for c in chars
        ):
            try:
                out["shown"] = self.op_show(show, "all")
            except (Refused, ValueError):
                pass
        return out

    def op_show(self, name: str, section: str = "summary") -> dict:
        _, ch = self.load_char(name)
        out: dict = {"summary": self._char_summary(ch)}
        if section in ("stats", "all"):
            out["stats"] = ch.stats_view()
        if section in ("skills", "all"):
            out["skills"] = ch.skills_view()
            tree = self.tables.skill_tree(ch.class_id)
            out["skill_tree"] = {"tabs": tree["tabs"], "icon_file": tree["icon_file"]}
        if section in ("quests", "all"):
            out["quests"] = ch.quests_view()
        if section in ("waypoints", "all"):
            out["waypoints"] = ch.waypoints_view()
        if section in ("items", "all"):
            out["items"] = self._items_view(ch.items.items, level=ch.level, owner=ch)
            out["grids"] = self._grids(ch.class_id)
            out["equip_layout"] = self.tables.equip_layout(ch.class_id)
            belt_loc = EQUIP_SLOTS.index("belt")
            worn = next(
                (
                    o
                    for o in ch.items.items
                    if o.mode == MODE_EQUIPPED and o.location == belt_loc
                ),
                None,
            )
            out["belt_boxes"] = self.tables.belt_boxes(worn.code if worn else None)
        if section in ("mercenary", "all"):
            out["mercenary"] = self._merc_view(ch)
        # what it wore when it died; a character without corpse items has no such key
        if section in ("corpse", "all") and ch.corpses and ch.corpses.items:
            out["corpse"] = {
                "corpses": len(ch.corpse_heads),
                "items": self._items_view(
                    ch.corpses.items, level=ch.level, class_id=ch.class_id
                ),
            }
        if section in ("pd2", "all"):
            out["pd2"] = ch.pd2_view()
            out["pd2"]["account_stats"] = self._account_stats_view(ch.hardcore)
        return out

    def _grids(self, class_id: int | None) -> dict:
        """Grid sizes [w, h] from Inventory.txt: a character's inventory/stash/cube, or
        (class_id None) a shared-stash tab. A grid the tables do not have is left out."""
        pages = (
            {"shared": PAGE_STASH}
            if class_id is None
            else {"inventory": PAGE_INVENTORY, "stash": PAGE_STASH, "cube": PAGE_CUBE}
        )
        out = {}
        for name, page in pages.items():
            try:
                out[name] = list(self.tables.grid(page, class_id or 0))
            except (ValueError, IndexError):
                pass
        return out

    def _worn_set_lists(
        self,
        items: list[Item],
        owner: Character | None = None,
        merc_info: dict | None = None,
        merc_level: int | None = None,
    ) -> dict[int, list[list[dict]]]:
        """{id(item): its partial-set bonus lists that are on} for each worn set item of `items`, as the
        sheet counts them (sheet.item_set_lists after the requirement check): the character `owner`'s
        weapon set in use, and the other set's hands against that set; or the mercenary of type
        `merc_info` at `merc_level` (sheet.compute_merc). Empty when nothing worn is a set item or the
        sheet cannot be worked out (the item list must never fail on it)."""
        if not any(
            it.mode == MODE_EQUIPPED and it.quality == 5 and it.set_bonus_stats
            for it in items
        ):
            return {}
        t = self.tables
        out: dict[int, list[list[dict]]] = {}
        try:
            if owner is not None:
                ws_active = 2 if sheetmod._active_set(owner) == 1 else 1
                _, worn_active = sheetmod._eval_worn_reqs(owner, t, items, ws_active)
                for w in worn_active:
                    if w.slot != "charm" and w.reason != sheetmod.OTHER_SET:
                        out[id(w.item)] = sheetmod.item_set_lists(t, w, worn_active)
                other = sheetmod.HANDS[3 - ws_active]
                if any(
                    it.mode == MODE_EQUIPPED
                    and it.quality == 5
                    and it.set_bonus_stats
                    and it.location in other
                    for it in items
                ):
                    _, worn_other = sheetmod._eval_worn_reqs(
                        owner, t, items, 3 - ws_active
                    )
                    for w in worn_other:
                        if w.slot != "charm" and w.item.location in other:
                            out[id(w.item)] = sheetmod.item_set_lists(t, w, worn_other)
            elif merc_info is not None and merc_level is not None:
                ctx = sheetmod.Ctx(
                    t=t,
                    level=merc_level,
                    class_id=0,
                    ops=sheetmod._op_table(t),
                    player=False,
                    mon_class=int(merc_info.get("class", -1)),
                    base=sheetmod.merc_base(t, merc_info, merc_level),
                    lean=True,
                )
                worn = sheetmod.gather(t, items, 1)
                sheetmod._build_parts(t, ctx, worn, 0)
                sheetmod.check_requirements(
                    t, ctx, worn, lambda: sheetmod._build_parts(t, ctx, worn, 0)
                )
                for w in worn:
                    if w.slot != "charm":
                        out[id(w.item)] = sheetmod.item_set_lists(t, w, worn)
        except Exception:  # noqa: BLE001 - a sheet that cannot be worked out must not stop the item list
            return {}
        return out

    def _items_view(
        self,
        items: list[Item],
        shared: bool = False,
        level: int | None = None,
        owner: Character | None = None,
        class_id: int | None = None,
        merc_info: dict | None = None,
    ) -> list[dict]:
        """Items as described for display; `level` = the owning character's level (per-level
        stats read as in game), None for the shared stash. `owner`: the character whose inventory
        they are in, whose missing life % the missing-life radius line shows (D1195.1); None (the
        shared stash, a mercenary) shows the stored value. `class_id`: the class for the level requirement when
        there is no `owner` (a corpse's items); None is the game's non-player case. `merc_info`: the
        mercenary type (merc.types) whose gear `items` is, at `level`. A worn set item's header values
        count the partial-set bonus lists that are on for its wearer (_worn_set_lists)."""
        t = self.tables
        keys = item_keys(items)
        missing = None
        if owner is not None:
            try:
                missing = sheetmod.missing_life(owner, t, items)
            except Exception:  # noqa: BLE001 - a sheet that cannot be worked out must not stop the item list
                missing = None
        cls = owner.class_id if owner is not None else class_id
        active_sets = self._worn_set_lists(
            items, owner=owner, merc_info=merc_info, merc_level=level
        )
        out = [
            dict(
                it.describe(
                    t,
                    level,
                    missing_life=missing,
                    class_id=cls,
                    active_set_lists=active_sets.get(id(it)),
                ),
                index=i,
                key=keys[i],
            )
            for i, it in enumerate(items)
        ]
        if (
            shared
        ):  # in the shared stash the item's location is its tab (see parse_where)
            for d, it in zip(out, items):
                if it.mode == MODE_STORED and it.page == PAGE_STASH:
                    d["where"] = f"shared tab {it.location} ({it.x},{it.y})"
        return out

    def op_items(self, owner: str) -> dict:
        hc = stash_owner(owner)
        if hc is not None:
            _, st = self.load_stash(hc)
            return {
                "owner": HC_SHARED if hc else "shared",
                "items": self._items_view(st.items.items, shared=True),
                "grids": self._grids(None),
                "tabs": SHARED_TABS,
            }
        _, ch = self.load_char(owner)
        return {
            "owner": ch.name,
            "items": self._items_view(ch.items.items, level=ch.level, owner=ch),
            "grids": self._grids(ch.class_id),
            "equip_layout": self.tables.equip_layout(ch.class_id),
        }

    def op_stash(self, hardcore: bool = False) -> dict:
        """The softcore shared stash, or with `hardcore` pd2_hc_shared.stash (D664.1)."""
        _, st = self.load_stash(_bool(hardcore, "hardcore"))
        return {
            "summary": st.summary(),
            "items": self._items_view(st.items.items, shared=True),
            "grids": self._grids(None),
            "tabs": SHARED_TABS,
        }

    def op_find(
        self,
        query: str = "",
        limit: int = finder.MAX_RESULTS,
        sort: str = "match",
        rolls: str = "any",
        owners: list | None = None,
    ) -> dict:
        """Find anywhere: items matching `query` on every character (inventory, personal stash,
        cube, worn, belt, mercenary, corpse, Iron Golem; socketed items too) and in the shared stashes (the hardcore one
        as owner "hc shared"), plus their non-zero currency counters. A save whose inside name is not its file's is
        skipped, as op_list does not open it. Read-only, so it works while the game runs; a file
        that does not parse right now (the game may be writing it) is listed in `skipped`.
        Results carry their rolls' ranges; `sort` ("match", "best", "worst") and `rolls` ("any",
        "variable", "perfect", "worst") use the roll quality (DECISIONS 49). The query may be empty
        only with a roll filter. `owners` (character names, "shared", "hc shared"): only their items,
        chosen before the cut, and up to `limit` of each."""
        if owners is not None and (
            not isinstance(owners, list) or not all(isinstance(o, str) for o in owners)
        ):
            raise Refused("owners must be a list of names")
        if sort not in finder.SORTS:
            raise Refused(f"sort must be one of {', '.join(finder.SORTS)}")
        if rolls not in finder.ROLL_FILTERS:
            raise Refused(f"rolls must be one of {', '.join(finder.ROLL_FILTERS)}")
        if (
            not isinstance(query, str)
            or len(query) > 60
            or (not query.strip() and rolls == "any")
        ):
            raise Refused("query must be 1-60 characters (or empty with a roll filter)")
        if (
            not isinstance(limit, int)
            or isinstance(limit, bool)
            or not 1 <= limit <= finder.MAX_RESULTS
        ):
            raise Refused(f"limit must be 1-{finder.MAX_RESULTS}")
        t = self.tables
        entries: list[dict] = []
        skipped = []
        searched = 0
        for f in sorted(self.save_dir.glob("*.d2s"), key=lambda p: p.stem.lower()):
            try:
                ch = Character.parse(f.read_bytes(), t)
            except Exception as e:  # noqa: BLE001 - one bad file must not hide the rest
                skipped.append({"file": f.name, "error": str(e)[:200]})
                continue
            if (
                ch.name.lower() != f.stem.lower()
            ):  # copied or renamed in Windows: not opened, as in op_list
                skipped.append(
                    {
                        "file": f.name,
                        "error": f"name inside the file is {ch.name!r}, file is {f.stem!r}",
                    }
                )
                continue
            searched += 1
            items = ch.items.items
            entries += finder.index_items(
                t, ch.name, items, item_keys(items), level=ch.level
            )
            if ch.merc_items:
                entries += finder.index_items(
                    t, ch.name, ch.merc_items.items, None, section="mercenary"
                )
            if ch.corpses:
                entries += finder.index_items(
                    t, ch.name, ch.corpses.items, None, section="corpse"
                )
            if ch.golem_item is not None:
                entries += finder.index_items(
                    t, ch.name, [ch.golem_item], None, section="golem"
                )
        if self._stash_path(
            False
        ).exists():  # not there until a softcore character has been played
            try:
                _, st = self.load_stash()
                items = st.items.items
                entries += finder.index_items(
                    t, "shared", items, item_keys(items), shared=True
                )
                entries += finder.index_currency(t, st.currency())
            except Exception as e:  # noqa: BLE001
                skipped.append({"file": STASH_FILE, "error": str(e)[:200]})
        if self._stash_path(
            True
        ).exists():  # the hardcore characters' shared stash, its own owner (D664.1)
            try:
                _, st = self.load_stash(True)
                items = st.items.items
                entries += finder.index_items(
                    t, HC_SHARED, items, item_keys(items), shared=True
                )
                entries += finder.index_currency(t, st.currency(), owner=HC_SHARED)
            except Exception as e:  # noqa: BLE001
                skipped.append({"file": HC_STASH_FILE, "error": str(e)[:200]})
        out = finder.search(
            entries,
            query,
            limit,
            t,
            sort,
            rolls,
            None if owners is None else set(owners),
        )
        out.update(characters=searched, skipped=skipped, sort=sort, rolls=rolls)
        return out

    def op_item_codes(self, query: str = "", limit: int = 25) -> dict:
        t = self.tables
        q = query.lower().strip()
        hits = []
        for code, d in t.items.items():
            name = clean(t.item_name(code))
            if not q or q in code.lower() or q in name.lower():
                hits.append(
                    {
                        "code": code,
                        "name": name,
                        "kind": d.kind,
                        "size": f"{d.width}x{d.height}",
                    }
                )
        return {"items": hits[:limit], "total": len(hits)}

    def op_item_images(self, names: list) -> dict:
        """Inventory graphics as base64 PNGs: {"images": {name: png}, "missing": [names]}.

        Names are the `inv` values items describe (at most 64, [A-Za-z0-9_]{1,48}; a tinted
        picture ends in "__<InvTrans>_<colour>"). Read
        from the install's MPQs, cached under data_dir/images/<MPQ fingerprint>; no save
        file is opened."""
        names = valid_names(names)  # ValueError -> Refused, before anything is opened
        if not self.game_dir:
            raise Refused("no game_dir configured to read item graphics from")
        try:
            store = ImageStore(self.game_dir, self.data_dir / "images")
        except FileNotFoundError as e:
            raise Refused(str(e)) from e
        return store.get(names)

    def op_skill_icons(self, class_name: str) -> dict:
        """The skill icons of a class (every skill of it that SkillDesc.txt gives an IconCel),
        as base64 PNGs keyed by IconCel: {"class", "file", "icons": {cel: png}, "missing"}.
        Read from the install's MPQs like item_images, cached the same way; no save file is
        opened."""
        if not isinstance(class_name, str):
            raise Refused("class_name must be a class name")
        match = [
            i for i, c in enumerate(CLASSES) if c.lower() == class_name.strip().lower()
        ]
        if not match:
            raise Refused(
                f"unknown class {class_name[:30]!r} (one of {', '.join(CLASSES)})"
            )
        if not self.game_dir:
            raise Refused("no game_dir configured to read skill icons from")
        tree = self.tables.skill_tree(match[0])
        cels = sorted({s["icon"] for s in tree["skills"].values() if s["icon"] >= 0})
        try:
            store = ImageStore(self.game_dir, self.data_dir / "images")
        except FileNotFoundError as e:
            raise Refused(str(e)) from e
        return dict(
            store.skill_icons(tree["icon_file"], cels), **{"class": CLASSES[match[0]]}
        )

    def op_skill_info(
        self, class_name: str, skill: int, points: dict | None = None
    ) -> dict:
        """What the game's skill-tree panel shows for one skill (pd2save.skillinfo): name,
        short/long description, reqlevel, maxlvl, prerequisites, the dsc2 lines ("base", at
        max(level, 1)), the desc lines at the level ("current", [] at 0) and the next level
        ("next", [] at 99), and the synergies (dsc3). `points` maps the class's skill ids to
        hard points (0-99, missing = 0); items, oskills and auras are not counted. Lines that
        cannot be worked out are left out and counted in "skipped"; strings the tables lack
        are counted in "missing_strings". Pure tables: no save file is opened."""
        if not isinstance(class_name, str):
            raise Refused("class_name must be a class name")
        match = [
            i for i, c in enumerate(CLASSES) if c.lower() == class_name.strip().lower()
        ]
        if not match:
            raise Refused(
                f"unknown class {class_name[:30]!r} (one of {', '.join(CLASSES)})"
            )
        cid = match[0]
        own = {sid for sid, _ in self.tables.class_skills(cid)}
        if isinstance(skill, bool) or not isinstance(skill, int):
            raise Refused("skill must be a skill id")
        if skill not in own:
            raise Refused(f"skill {skill} is not a {CLASSES[cid]} skill")
        if points is None:
            points = {}
        if not isinstance(points, dict):
            raise Refused("points must map skill ids to hard points")
        if len(points) > len(own):
            raise Refused("too many skills in points")
        pts: dict[int, int] = {}
        for key, value in points.items():
            if isinstance(key, bool) or not isinstance(key, (int, str)):
                raise Refused("points keys must be skill ids")
            if isinstance(key, str):
                if not key.isdigit() or len(key) > 4:
                    raise Refused(f"bad skill id {key[:10]!r} in points")
                key = int(key)
            if key not in own:
                raise Refused(f"skill {key} in points is not a {CLASSES[cid]} skill")
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= 99
            ):
                raise Refused(f"points for skill {key} must be 0-99")
            if key in pts:
                raise Refused(f"skill {key} is given twice in points")
            pts[key] = value
        return skill_info(self.tables, cid, skill, pts)

    def op_export(
        self,
        name: str,
        format: str = "d2s",
        carry_shared: bool = False,
        include_shared: bool = False,
        checked: bool = False,
    ) -> dict:
        """Read-only: a character's .d2s exactly as it is on disk (base64), the JSON bug-free-eureka's
        export page takes (pd2save/export.py), or a zip for another player (Forge #188): the .d2s, the
        character's PlugY page file if there is one, a README.txt and, on request, the shared stash.
        `carry_shared`: a copy of the character with the items of the stashes the receiver will not
        have (PD2 shared stash, PlugY pages) placed in its personal stash, cube and inventory where
        they fit; `left_behind` lists exactly what does not come along. The files on disk are never
        changed. No lock and no game check, like the other reads; each file is read once.
        `checked` (the plain .d2s only): the file passes the check an upload gets (_check_upload_d2s, the game
        check included) or the export is refused with why, `character` is its summary and `card` link_card's
        numbers of it (None when its sheet cannot be made); bisburg.com keeps a build in an account only so
        (Forge #932, D932.2, D932.9)."""
        carry_shared = _bool(carry_shared, "carry_shared")
        include_shared = _bool(include_shared, "include_shared")
        checked = _bool(checked, "checked")
        if checked and (format != "d2s" or carry_shared):
            raise Refused("a checked export is the plain .d2s")
        if format not in EXPORT_FORMATS:
            raise Refused(f"format must be one of {', '.join(EXPORT_FORMATS)}")
        if carry_shared and format == "json":
            raise Refused(
                "carrying shared-stash items works for the .d2s and the zip, not the JSON"
            )
        if include_shared and format != "zip":
            raise Refused("the shared stash file only goes into the zip")
        if include_shared and carry_shared:
            raise Refused(
                "choose one: carry the shared items into the character, or send the shared stash file"
            )
        p = self._char_path(name)
        if p.is_symlink() or not p.is_file():
            raise Refused(
                f"refusing to export {p.name}: not a plain file in the Save folder"
            )
        if p.stat().st_size > MAX_EXPORT_BYTES:
            raise Refused(f"{p.name} is larger than {MAX_EXPORT_BYTES} bytes")
        data = p.read_bytes()
        out = {
            "name": p.stem,
            "file": p.name,
            "format": format,
            "size": len(data),
            "sha256": _sha(data),
        }
        try:
            ch = Character.parse(data, self.tables)
        except (SaveFormatError, ItemParseError, EOFError) as e:
            if format == "json" or carry_shared:
                raise Refused(
                    f"{p.name} does not parse with the installed PD2 tables: {e}"
                ) from e
            ch = None
        out["parses"] = ch is not None
        if checked:
            too_big = gamecheck.file_size_problems(data)
            if too_big:
                raise Refused(f"{p.name}: the game would not load it: {too_big[0]}")
            good = self._check_upload_d2s(p.name, data)
            out["character"] = good.summary()
            try:  # a shared build's preview card (D932.9), worked out once here and kept with the build
                out["card"] = self._card(good)
            except Refused:
                out["card"] = None
        if format == "json":
            rip, left_out = exporter.rip_json(ch, self.tables)
            out.update(
                {"json_format": exporter.FORMAT, "json": rip, "left_out": left_out}
            )
            return out
        carried: list[dict] = []
        left: list[dict] = []
        if carry_shared:
            sources, left = self._own_carry_sources(p, ch)
            carried, unplaced = self._carry(ch, sources)
            left = unplaced + left
            data, _ = self._compact_fillers(p, ch.to_bytes())
            self._validate(p, data)  # never hand out a file the game would refuse
            out.update({"carried": carried, "left_behind": left})
        if format == "d2s":
            out.update(
                {
                    "size": len(data),
                    "sha256": _sha(data),
                    "data": base64.b64encode(data).decode("ascii"),
                }
            )
            return out
        files = [(p.name, data)]
        kept_plugy: list[str] = []
        d2x, sss = bundler.plugy_files(p.stem, bool(ch and ch.hardcore))
        if not carry_shared:  # carried: those pages are inside the .d2s now, and PlugY must not get them twice
            body = self._plain_save_file(d2x)
            if body is not None:
                files.append((d2x, body))
                kept_plugy.append(d2x)
            if include_shared:
                for fname in sss:
                    body = self._plain_save_file(fname)
                    if body is not None:
                        files.append((fname, body))
                        kept_plugy.append(fname)
                        break
                stash_name = HC_STASH_FILE if (ch and ch.hardcore) else STASH_FILE
                body = self._plain_save_file(stash_name)
                if body is not None:
                    files.append((stash_name, body))
        summary = self._char_summary(ch) if ch else {"name": p.stem}
        text = bundler.readme(
            name=p.stem,
            char=summary,
            files=[f for f, _ in files],
            game_data=Path(self.tables.source).name or "unknown",
            item_formats=self._item_formats(ch),
            exported=time.strftime("%Y-%m-%d", time.gmtime(self.clock())),
            carried=carried,
            left=left,
            kept_plugy=kept_plugy,
        )
        files.append(("README.txt", text.encode("utf-8")))
        blob = bundler.make_zip(files)
        out.update(
            {
                "file": f"{p.stem}.zip",
                "size": len(blob),
                "sha256": _sha(blob),
                "data": base64.b64encode(blob).decode("ascii"),
                "files": [{"name": f, "size": len(b)} for f, b in files],
            }
        )
        return out

    def _plain_save_file(self, fname: str) -> bytes | None:
        """A file directly in the Save folder (never through a symlink), or None."""
        f = self.save_dir / fname
        if f.is_symlink() or not f.is_file() or f.stat().st_size > MAX_EXPORT_BYTES:
            return None
        return f.read_bytes()

    @staticmethod
    def _item_formats(ch: Character | None) -> dict[int, int]:
        """Item format version -> count, over every item in the file (socketed ones too)."""
        out: dict[int, int] = {}
        if ch is None:
            return out
        stack = (
            list(ch.items.items)
            + list(ch.merc_items.items if ch.merc_items else [])
            + list(ch.corpses.items if ch.corpses else [])
            + ([ch.golem_item] if ch.golem_item is not None else [])
        )
        while stack:
            it = stack.pop()
            out[it.version] = out.get(it.version, 0) + 1
            stack += it.children
        return out

    def _own_carry_sources(
        self, p: Path, ch: Character
    ) -> tuple[list[tuple[str, Item]], list[dict]]:
        """Items in this install's stashes a receiver will not have, and the gold and currency that
        cannot come along (they are counters, not items)."""
        sources: list[tuple[str, Item]] = []
        left: list[dict] = []
        sp = self._stash_path(ch.hardcore)
        if sp.exists():
            _, st = self.load_stash(ch.hardcore)
            sources += [(f"shared tab {it.location}", it) for it in st.items.items]
            left += self._counters_left(st, hardcore=ch.hardcore)
        d2x, sss = bundler.plugy_files(p.stem, ch.hardcore)
        shared = next((f for f in sss if (self.save_dir / f).is_file()), None)
        for fname in [d2x] + ([shared] if shared else []):
            body = self._plain_save_file(fname)
            if body is None:
                continue
            try:
                ps = bundler.parse_plugy(body, self.tables)
            except bundler.BundleError as e:
                raise Refused(f"{fname}: {e}") from e
            sources += ps.items()
            if ps.gold:
                left.append(self._gold_left(ps.gold, f"PlugY shared stash ({fname})"))
        return sources, left

    @staticmethod
    def _gold_left(gold: int, where: str) -> dict:
        return {
            "kind": "gold",
            "name": f"{gold:,} gold",
            "from": where,
            "reason": "shared gold is a counter of that stash, not an item",
        }

    def _counters_left(self, st: SharedStash, hardcore: bool = False) -> list[dict]:
        where = "PD2 hardcore shared stash" if hardcore else "PD2 shared stash"
        out = []
        if st.gold:
            out.append(self._gold_left(st.gold, where))
        for code, n in st.currency().items():
            if n:
                out.append(
                    {
                        "kind": "currency",
                        "code": code,
                        "count": n,
                        "name": f"{n} x {clean(self.tables.item_name(code))}",
                        "from": where,
                        "reason": "currency tab counter, not an item",
                    }
                )
        return out

    def _carry(
        self, ch: Character, sources: list[tuple[str, Item]]
    ) -> tuple[list[dict], list[dict]]:
        """Copy each source item into the character's personal stash, then cube, then inventory,
        wherever it fits first (largest items first, then file order). Only the position bits are
        set (DECISIONS 6). Returns (carried, left behind), each in source order."""
        t = self.tables
        all_places = [parse_where(w) for w in CARRY_PLACES]
        has_cube = any(o.code.strip() == CUBE_CODE for o in ch.items.items)

        def size(it: Item) -> tuple[int, int]:
            d = t.item(it.code)
            return (d.width, d.height) if d else (1, 1)

        order = sorted(
            range(len(sources)),
            key=lambda i: (-size(sources[i][1])[0] * size(sources[i][1])[1], i),
        )
        results: dict[int, tuple[str, dict]] = {}
        # Sizes that found no room anywhere: every place only fills up, so an item at least that wide and that
        # tall cannot fit either and is not tried again (D313.8: each try rescans every item, so a stash of
        # thousands of copies of one small item took the whole 10 s of the public worker, with no reply).
        full: list[tuple[int, int]] = []
        for i in order:
            where, it = sources[i]
            w, h = size(it)
            is_cube = it.code.strip() == CUBE_CODE
            entry = {
                "kind": "item",
                "key": item_key(it),
                "code": it.code.strip(),
                "name": it.describe(t, None, rolls=False).get("name")
                or it.code.strip(),
                "from": where,
                "size": f"{w}x{h}",
            }
            if it.mode != MODE_STORED:
                results[i] = ("left", dict(entry, reason="not a stored item"))
                continue
            if is_cube and has_cube:
                results[i] = (
                    "left",
                    dict(entry, reason="character already has a Horadric Cube"),
                )
                continue
            if any(fw <= w and fh <= h for fw, fh in full):
                results[i] = (
                    "left",
                    dict(
                        entry,
                        reason="no room left in the personal stash, cube or inventory",
                    ),
                )
                continue
            moved = it.copy()
            places = [
                c
                for c in all_places
                if c.page != PAGE_CUBE or (has_cube and not is_cube)
            ]
            for c in places:
                try:
                    x, y = self._free_slot(ch.items.items, c, moved, ch.class_id)
                except Refused:
                    continue
                moved.set_position(c.mode, c.location, x, y, c.page)
                ch.items.items.append(moved)
                if is_cube and not has_cube:
                    has_cube = True
                    full.clear()
                results[i] = ("carried", dict(entry, to=f"{c.label} ({x},{y})"))
                if note := self._charm_note(moved):
                    results[i][1]["note"] = note
                break
            else:
                full.append((w, h))
                results[i] = (
                    "left",
                    dict(
                        entry,
                        reason="no room left in the personal stash, cube or inventory",
                    ),
                )
        carried = [
            results[i][1] for i in range(len(sources)) if results[i][0] == "carried"
        ]
        left = [results[i][1] for i in range(len(sources)) if results[i][0] == "left"]
        return carried, left

    # ------------------------------------------------------------ game data (read-only)
    # Each answers from the installed build's tables alone (pd2save.gamedata); no save file is
    # opened, so they answer while the game runs. Bad input raises ValueError -> Refused.
    def op_game_item(self, query: str, kind: str | None = None, limit: int = 5) -> dict:
        _want(query=(query, str), kind=(kind, (str, type(None))), limit=(limit, int))
        return gd_items.item_lookup(self.tables, query, kind, limit)

    def op_game_set(self, query: str) -> dict:
        _want(query=(query, str))
        return gd_items.set_lookup(self.tables, query)

    def op_cube_recipes(self, query: str, limit: int = 10) -> dict:
        _want(query=(query, str), limit=(limit, int))
        return gd_cube.cube_recipes(self.tables, query, limit)

    def op_skill_values(
        self,
        skill: str,
        level: int,
        char_class: str | None = None,
        synergies: dict | None = None,
    ) -> dict:
        _want(
            skill=(skill, str),
            level=(level, int),
            char_class=(char_class, (str, type(None))),
            synergies=(synergies, (dict, type(None))),
        )
        if synergies is not None and len(synergies) > 12:
            raise Refused("at most 12 synergy skills")
        return gd_skills.skill_values(self.tables, skill, level, char_class, synergies)

    def op_damage_targets(self, query: str = "", limit: int = 20) -> dict:
        """Monsters to pick as the sheet's damage target (D267.1), by name or Id, and the
        champion/unique modifiers that change resistances (D285.1)."""
        if (
            not isinstance(query, str)
            or isinstance(limit, bool)
            or not isinstance(limit, int)
        ):
            raise Refused("query must be text and limit a number")
        res = damage_mod.targets(self.tables, query, limit)
        res["mods"] = [
            {k: m[k] for k in ("key", "label", "kind")}
            for m in damage_mod.modifiers(self.tables)
        ]
        from . import simulate as sim

        # the simulator's other champion types (no resistance change, so not the sheet's): D780.1
        res["champion_types"] = sim.champion_types(self.tables)
        return res

    def op_monster_info(self, query: str, difficulty: str | None = None) -> dict:
        _want(query=(query, str), difficulty=(difficulty, (str, type(None))))
        return gd_monsters.monster_info(self.tables, query, difficulty)

    def op_area_info(
        self,
        query: str = "",
        difficulty: str | None = None,
        min_level: int | None = None,
    ) -> dict:
        _want(
            query=(query, str),
            difficulty=(difficulty, (str, type(None))),
            min_level=(min_level, (int, type(None))),
        )
        return gd_monsters.area_info(self.tables, query, difficulty, min_level)

    def op_drop_chance(
        self,
        source: str,
        item: str,
        difficulty: str = "hell",
        mf: int = 0,
        players: int = 1,
        party: int = 1,
        monster_level: int | None = None,
        kind: str | None = None,
        area: str | None = None,
        corrupted: bool = False,
        map_tier: int | None = None,
        map_mods: list | None = None,
        joined: int | None = None,
        uber_difficulty: int | None = None,
        dropped: list | None = None,
        low_life_think: bool = False,
    ) -> dict:
        opt_s, opt_i = (str, type(None)), (int, type(None))
        _want(
            source=(source, str),
            item=(item, str),
            difficulty=(difficulty, str),
            mf=(mf, int),
            players=(players, int),
            party=(party, int),
            monster_level=(monster_level, opt_i),
            kind=(kind, opt_s),
            area=(area, opt_s),
            corrupted=(corrupted, bool),
            map_tier=(map_tier, opt_i),
            map_mods=(map_mods, (list, type(None))),
            joined=(joined, opt_i),
            uber_difficulty=(uber_difficulty, opt_i),
            dropped=(dropped, (list, type(None))),
            low_life_think=(low_life_think, bool),
        )
        for m in map_mods or ():
            _want(map_mod=(m, str))
        return gd_drops.drop_chance(
            self.tables,
            source,
            item,
            difficulty,
            mf,
            players,
            party,
            monster_level,
            kind,
            area,
            corrupted=corrupted,
            map_tier=map_tier,
            map_mods=map_mods,
            joined=joined,
            uber_difficulty=uber_difficulty,
            dropped=dropped,
            low_life_think=low_life_think,
        )

    def op_breakpoints(
        self,
        char_class: str,
        kind: str,
        weapon: str | None = None,
        form: str | None = None,
        skill: str | None = None,
        skill_ias: int = 0,
        shield: bool = False,
        holy_shield: bool = False,
        value: int | None = None,
        weapon_ias: int = 0,
        offhand: str | None = None,
        offhand_ias: int = 0,
        level: int | None = None,
        targets: int | None = None,
    ) -> dict:
        opt_s = (str, type(None))
        opt_i = (int, type(None))
        _want(
            char_class=(char_class, str),
            kind=(kind, str),
            weapon=(weapon, opt_s),
            form=(form, opt_s),
            skill=(skill, opt_s),
            skill_ias=(skill_ias, int),
            shield=(shield, bool),
            holy_shield=(holy_shield, bool),
            value=(value, (int, type(None))),
            weapon_ias=(weapon_ias, int),
            offhand=(offhand, opt_s),
            offhand_ias=(offhand_ias, int),
            level=(level, opt_i),
            targets=(targets, opt_i),
        )
        if level is not None and not 1 <= level <= 99:
            raise ValueError("level (of the skill) must be 1-99")
        if targets is not None and not 1 <= targets <= 100:
            raise ValueError("targets must be 1-100")
        return gd_breakpoints.breakpoints(
            self.tables,
            char_class,
            kind,
            weapon=weapon,
            form=form,
            skill_ias=skill_ias,
            skill=skill,
            shield=shield,
            holy_shield=holy_shield,
            value=value,
            weapon_ias=weapon_ias,
            offhand=offhand,
            offhand_ias=offhand_ias,
            level=level,
            targets=targets,
        )

    def op_runewords(self) -> dict:
        """The runeword reference (D847.1): every enabled runeword, its rows and the bases each fits."""
        t = self.tables
        return {
            **gd_runewords.runewords(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }  # current -> <fingerprint>

    def op_bp_reference(self, who: str | None = None) -> dict:
        """The breakpoints reference (D859.2): no `who`, the pages; a class or mercenary slug, its tables."""
        _want(who=(who, (str, type(None))))
        return {
            **refmod.breakpoint_reference(self.tables, who),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_cube_reference(self) -> dict:
        """Every enabled cube recipe, marked stock, changed or PD2's own (D859.3)."""
        return {
            **refmod.cube_reference(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_corruption_reference(self, kind: str | None = None) -> dict:
        """The item kinds a corruption takes; with a kind's slug, its outcomes as the forge gives them (D859.4)."""
        _want(kind=(kind, (str, type(None))))
        return {
            **refmod.corruption_reference(self.tables, kind),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_patch_changes(self, group: str | None = None) -> dict:
        """The Patch changes page (D994.2): what changed from the set in use before to the one in use now, as kept in
        the set's folder (worked out and kept first where the earlier set is beside it, on the save host: D994.1); with a
        group's key, that group's every change. `earlier` False: there is no earlier set yet."""
        _want(group=(group, (str, type(None))))
        src = Path(str(self.tables.source or "")).resolve()
        try:
            out = patchchanges.page(src, group)
        except ValueError as e:
            raise Refused(str(e)) from e
        if out.get("group"):  # each row links its own page (D1017.6)
            out["group"] = {
                **out["group"],
                "sections": patchchanges.class_rows(
                    self.tables,
                    patchchanges.link_rows(self.tables, out["group"]["sections"]),
                ),
            }  # and its classes (D1200.2)
        cls = [
            {
                "code": CLASS_CODES[i],
                "name": CLASSES[i],
                "slug": slug,
            }  # the class filter's choices (D1200.1)
            for i, slug in sorted(gd_classpages.slugs(self.tables).items())
            if 0 <= i < len(CLASS_CODES)
        ]
        return {**out, "classes": cls, "tables": src.name}

    def op_base_index(self) -> dict:
        """The item base pages' kinds, types and bases with their addresses (D991.1): tables only."""
        t = self.tables
        return {
            **gd_basepages.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_base_page(self, base: str) -> dict:
        """One item base page (D991.1): its numbers plain and ethereal, sockets by item level, its tiers and upgrade
        recipes, and the runewords, uniques and set items on it. Tables only; writes nothing."""
        _want(base=(base, str))
        try:
            return {
                **gd_basepages.page(self.tables, base),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_skill_index(self) -> dict:
        """The skill pages' classes, trees and skills with their addresses (D933.1): tables only."""
        t = self.tables
        return {
            **gd_skillpages.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_skill_page(
        self,
        skill: str,
        synergies: dict | None = None,
        level: int | None = None,
        all_levels: bool = False,
    ) -> dict:
        """One skill page (D933.1): the game's skill panel at every level of the page, synergies, prerequisites
        and the speed breakpoint table that applies. `synergies` ({synergy page slug: hard points}) counts the
        visitor's points in the skill's synergies (D944.1); `level` (1 to 60) adds the visitor's own skill level as
        a row of the table (D1400.1); `all_levels` adds every level 1 to 60 as `level_rows`, the prebuilt answer
        bisburg.com picks a visitor's level from (D1488.1). Tables only; writes nothing."""
        _want(
            skill=(skill, str),
            synergies=(synergies, (dict, type(None))),
            level=(level, (int, type(None))),
            all_levels=(all_levels, bool),
        )
        if synergies is not None and len(synergies) > 16:
            raise Refused("too many synergies")
        try:
            return {
                **gd_skillpages.page(self.tables, skill, synergies, level, all_levels),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_merc_index(self) -> dict:
        """The mercenary pages' acts and hire types with their addresses (D993.1): tables only."""
        t = self.tables
        return {
            **gd_mercpages.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_merc_page(self, merc: str) -> dict:
        """One mercenary type's page (D993.1): its skills and their levels, base stats and damage at every level of
        each difficulty, what it may wear and its speed breakpoints. Tables only; writes nothing."""
        _want(merc=(merc, str))
        try:
            return {
                **gd_mercpages.page(self.tables, merc),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_class_page(self, cls: str) -> dict:
        """One class's page (D1086.1): its skills by tree, its cast, hit recovery and block tables, the items that give
        +skills to it, its trees or its skills, its class-only bases and the mercenaries with its skills. Tables only;
        writes nothing."""
        _want(cls=(cls, str))
        try:
            return {
                **gd_classpages.page(self.tables, cls),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_ladder_only(self) -> dict:
        """The ladder-only page (D1095.1): every row the tables mark for ladder games only, and the stock 1.13c rows
        that were ladder-only, with what PD2 makes of them. Tables only; writes nothing."""
        return {
            **gd_ladder.page(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_best_places(self) -> dict:
        """The uniques and sets indexes' best place (D1174.1): each unique and set item's drop finder first row at
        its defaults, from the committed list (bestsources, built ahead of time). Tables only; writes nothing."""
        return {
            **gd_bestsources.first_places(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_quest_rewards(self) -> dict:
        """The quest rewards page (D1113.1): every quest reward the character keeps, by difficulty, each amount from
        the brain entry that reads it from the game's code, with the running totals. Tables only; writes nothing."""
        return {
            **gd_quests.page(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_affix_index(self) -> dict:
        """The affix lookup's bases with their addresses and item types (D905.1): tables only."""
        return {
            **gd_affixes.index(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_affix_table(self) -> dict:
        """Every magic prefix and suffix PD2's roll can pick, with its lines, levels, item types, group, rare and
        crafted columns and the item levels it can roll at on each item type (D1217.1): tables only."""
        return {
            **gd_affixtable.table(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_gem_table(self) -> dict:
        """Every rune and gem of Gems.txt with its required level, its mods in a weapon, an armor or helm and a
        shield, the cube recipes that make it and a rune's runewords (D1240.1): tables only."""
        return {
            **gd_gemtable.table(self.tables),
            "tables": Path(str(self.tables.source or "")).resolve().name,
        }

    def op_affix_lookup(
        self,
        base: str,
        ilvl: int = gd_affixes.DEFAULT_ILVL,
        quality: str = "magic",
        recipe: int | None = None,
        map_tier: int | None = None,
    ) -> dict:
        """Every prefix and suffix that can roll on a base (its slug or code) at an item level as a magic, rare or
        crafted item, with its weight and chance (D905.1)."""
        _want(
            base=(base, str),
            ilvl=(ilvl, int),
            quality=(quality, str),
            recipe=(recipe, (int, type(None))),
            map_tier=(map_tier, (int, type(None))),
        )
        try:
            res = gd_affixes.lookup(self.tables, base, ilvl, quality, recipe, map_tier)
        except gd_affixes.AffixError as e:
            raise Refused(str(e))
        return {**res, "tables": Path(str(self.tables.source or "")).resolve().name}

    def op_affix_search(self, query: str) -> dict:
        """The affixes whose name or stats match a query, with the item types and item levels they roll on and
        the base each is likeliest on (D905.4)."""
        _want(query=(query, str))
        try:
            res = gd_affixes.search(self.tables, query)
        except gd_affixes.AffixError as e:
            raise Refused(str(e))
        return {**res, "tables": Path(str(self.tables.source or "")).resolve().name}

    def op_drop_index(self) -> dict:
        """The drop finder's items and sources with their page slugs (D854.3): tables only."""
        t = self.tables
        return {
            **gd_dropfinder.index(t),
            "fights": gd_bosspages.drop_links(t),  # D855.4: boss pages
            "maps": gd_mappages.links(t),  # D906.5: map pages
            "areas": gd_areadrops.links(t),  # D996.1: per-area view
            "corrupted_level": gd_drops.CORRUPTED_LEVEL,  # D1528.1: "while corrupted"
            "tc": gd_tcs.links(t),  # D1110.4: treasure classes
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_fight_index(self) -> dict:
        """The boss fight pages' fights with their slugs (D855.1): tables only."""
        t = self.tables
        return {
            **gd_bosspages.index(t),
            "maps": gd_mappages.fight_maps(t),  # D906.5: map pages
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_stat_index(self) -> dict:
        """The stat search's rows (D992.1): every unique, set item, runeword and set bonus with each stat it gives
        as [lowest, highest], the stats' names and the item types to filter by. Tables only; writes nothing."""
        t = self.tables
        return {
            **gd_statsearch.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_gamble_index(self) -> dict:
        """The gambling odds page's bases and the DifficultyLevels gamble numbers (D1023.5): tables only."""
        t = self.tables
        return {
            **gd_gamble.bases(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_gamble_odds(
        self, clvl: int, base: str, difficulty: int = 2, windows_before: int = 0
    ) -> dict:
        """The gamble odds of one base for a character level (D1023.1-D1023.3): the item levels of a window slot
        showing it, its exceptional and elite chances, and per tier its quality shares and every unique and set
        item with its chance; windows_before: earlier windows of the same game, whose uniques count as dropped
        (D1040.1). Tables only; writes nothing."""
        _want(
            clvl=(clvl, int),
            base=(base, str),
            difficulty=(difficulty, int),
            windows_before=(windows_before, int),
        )
        try:
            return {
                **gd_gamble.odds(self.tables, clvl, base, difficulty, windows_before),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_gamble_item(self, item: str, difficulty: int = 2) -> dict:
        """Where a unique or set item (its drop finder slug) is likeliest in a gamble window (D1076.2): the
        gamble base and tier that show its base, the character level at which a slot of that base is the item
        most often, and that level's numbers as gamble_odds gives them. Tables only; writes nothing."""
        _want(item=(item, str), difficulty=(difficulty, int))
        try:
            return {
                **gd_gamble.best_level(self.tables, item, difficulty),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_gamble_rank(
        self, item: str, difficulty: int = 2, windows_before: int = 0
    ) -> dict:
        """Every character level 1-99 ranked by a unique's or set item's (drop finder slug) chance per gamble
        (D1139.1): per level the gamble base to buy and its slot chance, the best levels and each run of levels with
        no chance and why, as gamble_odds gives them; windows_before as gamble_odds takes it. Tables only."""
        _want(
            item=(item, str),
            difficulty=(difficulty, int),
            windows_before=(windows_before, int),
        )
        try:
            return {
                **gd_gamble.rank(self.tables, item, difficulty, windows_before),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_tc_index(self) -> dict:
        """The treasure class explorer's classes (D1110.1): every TreasureClassEx row and automatic class one names,
        its entries, NoDrop for 1-8 players, its ratios and the drop finder's sources that drop it. Tables only."""
        t = self.tables
        return {**gd_tcs.index(t), "tables": Path(str(t.source or "")).resolve().name}

    def op_roll_index(self) -> dict:
        """The roll checker's items (D1189.1): every unique, set item and runeword version with a property that rolls,
        with its ref and its page's slug. Tables only."""
        t = self.tables
        return {
            **gd_rollcheck.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_roll_check(self, item: str, values: dict | None = None) -> dict:
        """One item's variable rolls as the item editor reads them, each with its range and best end, and the verdict
        on each value typed for it (possible, its position 0 worst .. 1 best, perfect), D1189.1. Tables only."""
        _want(item=(item, str), values=(values if values is not None else {}, dict))
        try:
            return {
                **gd_rollcheck.check(self.tables, item, values),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_experience_index(self) -> dict:
        """The experience page's level table and the calculator's areas and limits (D1224.1): tables only."""
        t = self.tables
        return {
            **gd_experience.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_experience_calc(
        self,
        level: int,
        difficulty: str,
        area: str,
        monster: str = "",
        mlvl: int | None = None,
        players: int = 1,
        members: int = 1,
        others: int | None = None,
        item_exp: int = 0,
        kind: str = "normal",
    ) -> dict:
        """The experience one kill gives, step by step, and kills to the next level (D1224.2), with items' +%
        experience and a champion or unique (D1241.1). Tables only."""
        _want(
            level=(level, int),
            difficulty=(difficulty, str),
            area=(area, str),
            monster=(monster, str),
            players=(players, int),
            members=(members, int),
            item_exp=(item_exp, int),
            kind=(kind, str),
        )
        try:
            return {
                **gd_experience.calc(
                    self.tables,
                    level,
                    difficulty,
                    area,
                    monster,
                    mlvl,
                    players,
                    members,
                    others,
                    item_exp,
                    kind,
                ),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except gd_experience.ExperienceError as e:
            raise Refused(str(e)) from e

    def op_blockres_index(self) -> dict:
        """The block and resistance calculator's classes, shields, penalties and caps (D1118.1): tables only."""
        t = self.tables
        return {
            **gd_blockres.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_blockres_calc(
        self,
        cls: str,
        level: int,
        dex: int,
        shield: str,
        extra: int = 0,
        target: int = sheetmod.BLOCK_CAP,
        res: dict | None = None,
        maxres: dict | None = None,
        scrolls: int = 0,
    ) -> dict:
        """A block chance (class, level, dexterity, shield, extra block %; the dexterity a target block and the cap
        need) and each resistance per difficulty (gear totals, max-resist bonuses, Anya's scrolls), by the Sheet's
        own functions (D1118.1). Tables only."""
        _want(
            cls=(cls, str),
            level=(level, int),
            dex=(dex, int),
            shield=(shield, str),
            extra=(extra, int),
            target=(target, int),
            res=(res if res is not None else {}, dict),
            maxres=(maxres if maxres is not None else {}, dict),
            scrolls=(scrolls, int),
        )
        try:
            return {
                **gd_blockres.calc(
                    self.tables,
                    cls,
                    level,
                    dex,
                    shield,
                    extra,
                    target,
                    res,
                    maxres,
                    scrolls,
                ),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except gd_blockres.BlockResError as e:
            raise Refused(str(e)) from e

    def op_craft_index(self) -> dict:
        """The crafting calculator's recipes by family and the bases each takes (D1108.1): tables only."""
        t = self.tables
        return {
            **gd_crafting.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_craft_calc(
        self,
        recipe: int,
        base: str,
        clvl: int = gd_crafting.DEFAULT_CLVL,
        ilvl: int = gd_crafting.DEFAULT_ILVL,
    ) -> dict:
        """What a crafting recipe makes of a base (its slug or code) for a character level and the input's item level
        (D1108.1): the output's item level and affix level, the fixed mods, every prefix and suffix with its range
        and chance, the affix count, the required level and the affixes a higher level brings. Tables only."""
        _want(
            recipe=(recipe, int), base=(base, str), clvl=(clvl, int), ilvl=(ilvl, int)
        )
        try:
            return {
                **gd_crafting.calc(self.tables, recipe, base, clvl, ilvl),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except gd_crafting.CraftError as e:
            raise Refused(str(e)) from e

    def op_area_index(self) -> dict:
        """The area pages' areas with their addresses, levels and immunities (D990.1): tables only."""
        t = self.tables
        return {
            **gd_areapages.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_area_page(self, area: str) -> dict:
        """One area page (D990.1): each difficulty's level, monsters, packs and immunity mix, its super uniques
        and bosses. Tables only; writes nothing."""
        _want(area=(area, str))
        try:
            return {
                **gd_areapages.page(self.tables, area),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_monster_index(self) -> dict:
        """The monster pages' monsters with their addresses, levels, immunities and areas (D1223.1): tables only."""
        t = self.tables
        return {
            **gd_monsterpages.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_monster_mods(self) -> dict:
        """Every champion and unique monster modifier of MonUMod.txt with what it does in each difficulty, where it
        rolls and who may not take it (D1256.1): tables only."""
        t = self.tables
        return {
            **gd_monstermods.table(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_monster_page(self, monster: str) -> dict:
        """One monster page (D1223.1): per difficulty its level rule, numbers at each level, resistances and areas.
        Tables only; writes nothing."""
        _want(monster=(monster, str))
        try:
            return {
                **gd_monsterpages.page(self.tables, monster),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_map_index(self) -> dict:
        """The map pages' maps with their slugs, tiers, area levels and immunities (D906.1): tables only."""
        t = self.tables
        return {
            **gd_mappages.index(t),
            "tables": Path(str(t.source or "")).resolve().name,
        }

    def op_map_page(self, map: str, mods: list | None = None) -> dict:
        """One map page (D906.1): its monsters with their Hell resistances, its boss, its own drop rules and each
        rune's best chance per kill there. `mods`: the modifiers it carries that change drops, keys of its page's
        `mods.menu` (D1571.1). Tables only; writes nothing."""
        _want(map=(map, str), mods=(mods, (list, type(None))))
        try:
            return {
                **gd_mappages.page(self.tables, map, mods),
                "tables": Path(str(self.tables.source or "")).resolve().name,
            }
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_fight_page(
        self,
        fight: str,
        name: str | None = None,
        uber_difficulty: int | None = None,
        difficulty: str | None = None,
    ) -> dict:
        """One boss fight page (D855.1): the fight card by monster and row, in Hell or, for an act boss, in
        `difficulty` (D1489.1); with a character (`name`) what it takes per hit, as fight_card. Writes nothing."""
        _want(
            fight=(fight, str),
            name=(name, (str, type(None))),
            uber_difficulty=(uber_difficulty, (int, type(None))),
            difficulty=(difficulty, (str, type(None))),
        )
        ch = sheet = None
        if name is not None:
            ch, sheet = self._fight_sheet(name, None)
        try:
            return gd_bosspages.page(
                self.tables,
                fight,
                uber_difficulty,
                sheet,
                ch.name if ch is not None else None,
                difficulty,
            )
        except ValueError as e:
            raise Refused(str(e)) from e

    def op_drop_find(
        self,
        item: str,
        difficulty: str = "hell",
        mf: int = 0,
        players: int = 1,
        dropped: list | None = None,
        source: str = "all",
    ) -> dict:
        """Where an item drops best in one difficulty, every source the drop tool models (D854.1); dropped: unique
        items (names or rows) already dropped in this game (D1050.2); source "game": the normal game's places only,
        no map, map event or uber (D1451.1)."""
        _want(
            item=(item, str),
            difficulty=(difficulty, str),
            mf=(mf, int),
            players=(players, int),
            dropped=(dropped, (list, type(None))),
            source=(source, str),
        )
        return gd_dropfinder.find_item(
            self.tables, item, difficulty, mf, players, dropped=dropped, source=source
        )

    def op_drop_plan(
        self,
        item: str,
        difficulty: str = "hell",
        mf: int = 0,
        players: int = 1,
        source: str = "all",
    ) -> dict:
        """The farming planner's part for one item (D1115.1): every source `drop_find` ranks, in a short form;
        source "game": the normal game's places only (D1451.1)."""
        _want(
            item=(item, str),
            difficulty=(difficulty, str),
            mf=(mf, int),
            players=(players, int),
            source=(source, str),
        )
        return gd_dropfinder.plan_part(
            self.tables, item, difficulty, mf, players, source
        )

    def op_drop_rank(
        self,
        item: str | None = None,
        difficulty: str = "hell",
        mf: int = 0,
        players: int = 1,
        top: int = 3,
        items: list | None = None,
        runes: str | None = None,
        group: str | None = None,
    ) -> dict:
        """The chat's "where / best place to find X" (D860.1): every source ranked for an item by name; for a
        group (items, a rune range or a named group, D873.1) every source ranked by the group's chance."""
        _want(
            item=(item, (str, type(None))),
            difficulty=(difficulty, str),
            mf=(mf, int),
            players=(players, int),
            top=(top, int),
            items=(items, (list, type(None))),
            runes=(runes, (str, type(None))),
            group=(group, (str, type(None))),
        )
        if items is None and runes is None and group is None:
            if item is None:
                raise Refused("give item, or items, runes or group")
            return gd_dropfinder.rank(self.tables, item, difficulty, mf, players, top)
        if item is not None:
            items = [item] + list(items or [])
        return gd_dropfinder.rank_group(
            self.tables, items, runes, group, difficulty, mf, players, top
        )

    def op_base_rank(
        self,
        item: str,
        by: str | None = None,
        ethereal: str = "auto",
        char_class: str | None = None,
        max_str: int | None = None,
        top: int = 5,
    ) -> dict:
        """The chat's "best base for X" (D872.1): every base of a runeword, or every tier of a unique or set item,
        ranked with the reason for each base's place. Tables only."""
        _want(
            item=(item, str),
            by=(by, (str, type(None))),
            ethereal=(ethereal, str),
            char_class=(char_class, (str, type(None))),
            max_str=(max_str, (int, type(None))),
            top=(top, int),
        )
        return gd_baserank.rank_bases(
            self.tables, item, by, ethereal, char_class, max_str, top
        )

    def op_drop_source(
        self,
        source: str,
        difficulty: str = "hell",
        mf: int = 0,
        players: int = 1,
        area: int | None = None,
        kind: str | None = None,
        category: str = "rune",
        offset: int = 0,
        low_life_think: bool = False,
    ) -> dict:
        """What one monster or boss drops of one category, CHUNK items a call (D854.1); `low_life_think` for the
        Treasure Fallen's tenth drop (D1207.1)."""
        _want(
            source=(source, str),
            difficulty=(difficulty, str),
            mf=(mf, int),
            players=(players, int),
            area=(area, (int, type(None))),
            kind=(kind, (str, type(None))),
            category=(category, str),
            offset=(offset, int),
            low_life_think=(low_life_think, bool),
        )
        return gd_dropfinder.source_drops(
            self.tables,
            source,
            difficulty,
            mf,
            players,
            area,
            kind,
            category,
            offset,
            low_life_think,
        )

    def op_drop_area(
        self,
        area: str,
        difficulty: str = "hell",
        mf: int = 0,
        players: int = 1,
        category: str = "rune",
        offset: int = 0,
        corrupted: bool = False,
        mods: list | None = None,
    ) -> dict:
        """Every item of one category ranked by its best chance per kill in one area page's area (D996.1), from
        `offset` on, as many items as areadrops.AREA_SECONDS of CPU allow; `next` goes on. `corrupted`: the area as
        the corrupted zone, Hell only (D1528.1). `mods`: a map area's modifiers, keys of its map page's `mods.menu`
        (D1571.1)."""
        _want(
            area=(area, str),
            difficulty=(difficulty, str),
            mf=(mf, int),
            players=(players, int),
            category=(category, str),
            offset=(offset, int),
            corrupted=(corrupted, bool),
            mods=(mods, (list, type(None))),
        )
        return gd_areadrops.area_drops(
            self.tables,
            area,
            difficulty,
            mf,
            players,
            category,
            offset,
            corrupted,
            mods,
        )

    def op_drop_corrupted(
        self, item: str, areas: list, mf: int = 0, players: int = 1
    ) -> dict:
        """One item ranked over the areas a corrupted zone takes (Levels.txt ids, the caller's list), each as the
        corrupted zone in Hell, best chance per kill first (D1569.1)."""
        _want(
            item=(item, str), areas=(areas, list), mf=(mf, int), players=(players, int)
        )
        return gd_areadrops.item_corrupted(self.tables, item, areas, mf, players)

    def op_rune_list(self) -> dict:
        return gd_watch.rune_list(self.tables)

    def op_watch_resolve(self, query: str) -> dict:
        _want(query=(query, str))
        return gd_watch.watch_resolve(self.tables, query)

    def backup_meta(self, bid: str) -> dict | None:
        try:
            bdir = (self.backup_dir / bid).resolve()
            if bdir.parent != self.backup_dir.resolve() or not bdir.is_dir():
                return None
            meta = bdir / "meta.json"
            if not meta.exists():
                return None
        except (OSError, ValueError):
            return None
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            m = None
        if isinstance(m, dict) and isinstance(m.get("files"), dict):
            return m
        files: dict[str, str] = {}
        try:
            for p in sorted(bdir.iterdir(), key=lambda p: p.name):
                with contextlib.suppress(OSError):
                    if p.is_file() and (
                        p.suffix.lower() == ".d2s" or p.name in STASH_FILES
                    ):
                        files[p.name] = _sha(p.read_bytes())
        except OSError:
            return None
        if not files:
            return None
        parts = bdir.name.split("-", 3)
        op = parts[3] if len(parts) == 4 else ""
        ts = None
        if len(parts) >= 2:
            hms, sep, us = parts[1].partition(".")
            if not sep or (us.isdigit() and len(us) == 6):
                with contextlib.suppress(ValueError):
                    t = time.strptime(f"{parts[0]}-{hms}", "%Y%m%d-%H%M%S")
                    ts = calendar.timegm(t) + (int(us) / 1e6 if sep else 0.0)
        if ts is None:
            try:
                ts = bdir.stat().st_mtime
            except OSError:
                ts = 0.0
        return {"op": op, "args": {}, "time": ts, "files": files, "damaged": True}

    def op_backups(self, name: str | None = None) -> dict:
        """Newest first: every backup of the 50 newest presses (a group, or a backup made outside one)."""
        out, seen = [], set()
        if self.backup_dir.exists():
            for d in sorted(self.backup_dir.iterdir(), reverse=True):
                with contextlib.suppress(OSError):
                    if not d.is_dir():
                        continue
                    m = self.backup_meta(d.name)
                    # take_file_name's copy is a save whose name is not its file's: every write refuses it
                    if m is None or m.get("op") == "take_file_name":
                        continue
                    files = list(m.get("files", {}))
                    if name and not any(
                        Path(f).stem.lower() == name.lower() for f in files
                    ):
                        continue
                    group = _group_of(m)
                    key = group or d.name
                    if key not in seen:
                        if len(seen) >= 50:
                            break
                        seen.add(key)
                    out.append(
                        {
                            "id": d.name,
                            "op": m.get("op"),
                            "time": m.get("time"),
                            "files": files,
                            "group": group,
                        }
                    )
        return {"backups": out}

    def group_backups(self, groups) -> dict[str, list[str]]:
        """{group: the ids of every backup that press made, oldest first} for each of `groups`, from one look
        through the backups folder."""
        out: dict[str, list[str]] = {g: [] for g in groups}
        if out and self.backup_dir.exists():
            for d in sorted(self.backup_dir.iterdir(), key=lambda d: d.name):
                with contextlib.suppress(OSError):
                    g = _group_of(self.backup_meta(d.name)) if d.is_dir() else None
                    if g in out:
                        out[g].append(d.name)
        return out

    def _held(self) -> dict[str, list[tuple]]:
        """{save file name, lower-cased: [(backup time, the name as that backup spells it, its press, damaged)], newest
        first} over every backup Put back may use (all but take_file_name's, whose copy every write refuses). Read
        again only when the backups folder changes (each backup is a new folder in it; the count too, as two made
        within one clock tick of Windows can leave the same time on it)."""
        try:
            stamp = (
                self.backup_dir.stat().st_mtime_ns,
                len(os.listdir(self.backup_dir)),
            )
        except OSError:
            return {}
        if self._gone and self._gone[0] == stamp:
            return self._gone[1]
        held: dict[str, list[tuple]] = {}
        with contextlib.suppress(OSError):
            for d in sorted(
                self.backup_dir.iterdir(), reverse=True
            ):  # ids sort by time: newest first
                with contextlib.suppress(OSError):
                    m = self.backup_meta(d.name) if d.is_dir() else None
                    if m is None or m.get("op") == "take_file_name":
                        continue
                    t = m.get("time") if isinstance(m.get("time"), (int, float)) else 0
                    for fn in m["files"]:
                        held.setdefault(str(fn).lower(), []).append(
                            (t, str(fn), _group_of(m) or d.name, bool(m.get("damaged")))
                        )
        self._gone = (stamp, held, None)
        return held

    def gone_files(self) -> list[dict]:
        """Characters BISburg kept copies of that are no longer in the Save folder, newest first, at most 20:
        {file, name, time (the newest backup holding it), count (the presses holding it)}. Kept until the backups
        folder or the Save folder's character files change, so the page's frequent state poll stays cheap."""
        held = self._held()
        try:
            here = frozenset(f.name.lower() for f in self.save_dir.glob("*.d2s"))
        except OSError:
            return []
        if self._gone and self._gone[2] and self._gone[2][0] == here:
            return [dict(g) for g in self._gone[2][1]]
        out = []
        for key, copies in held.items():
            copies = [
                c for c in copies if not c[3]
            ]  # a damaged record is not offered here
            if not copies or not key.endswith(".d2s") or key in here:
                continue
            try:
                validate_name(copies[0][1][:-4])
            except ValueError:
                continue
            out.append(
                {
                    "file": copies[0][1],
                    "name": copies[0][1][:-4],
                    "time": max(c[0] for c in copies),
                    "count": len({c[2] for c in copies}),
                }
            )
        out = sorted(out, key=lambda g: -g["time"])[:20]
        if self._gone:
            self._gone = (self._gone[0], self._gone[1], (here, out))
        return [dict(g) for g in out]

    def has_backups(self, file_name: str) -> bool:
        """True when a backup Put back may use (any but take_file_name's) holds `file_name`, in any case, or, on a
        throwaway copy, the real folder's backups did (prior_backups)."""
        key = str(file_name).lower()
        return bool(self._held().get(key)) or key in self._prior_backups

    # ------------------------------------------------------------ character writes
    def _save_char(self, path: Path, ch: Character, op: str, args: dict) -> dict:
        res = self._commit([(path, ch.to_bytes())], op, args)
        res["character"] = self._char_summary(ch)
        return res

    def op_set_level(self, name: str, level: int, grant_points: bool = True) -> dict:
        p, ch = self.load_char(name)
        ch.set_level(int(level), grant_points=_bool(grant_points, "grant_points"))
        return self._save_char(p, ch, "set_level", {"name": name, "level": level})

    def op_revive_character(self, name: str) -> dict:
        """Make a dead hardcore character playable again: clear the 'died' bit and refill life, mana and stamina."""
        p, ch = self.load_char(name)
        if not ch.hardcore:
            raise Refused(f"{name} is softcore: only a hardcore character stays dead")
        if not ch.died:
            raise Refused(f"{name} is not dead")
        ch.died = False
        for cur, top in (
            ("hitpoints", "maxhp"),
            ("mana", "maxmana"),
            ("stamina", "maxstamina"),
        ):
            raw = ch._raw(top)
            if ch._raw(cur) != raw:  # a pool the file lacks gets no zero entry
                ch._set_raw(cur, raw)
        return self._save_char(p, ch, "revive_character", {"name": name})

    def hardcore_plan(self, name: str, hardcore) -> tuple[Path, Character]:
        """What set_hardcore checks, on a fresh read of the file; the step's plan line (charview.describe)
        refuses with the same words. A dead hardcore character is revived first, so the life refill stays in
        op_revive_character; corpse items are taken back first, as a hardcore character has no corpse."""
        hc = _bool(hardcore, "hardcore")
        p, ch = self.load_char(name)
        if ch.hardcore == hc:
            raise Refused(f"{name} is already {'hardcore' if hc else 'softcore'}")
        if ch.hardcore and ch.died:
            raise Refused(f"revive {name} first (Revive), then switch it")
        if hc and ch.corpses and ch.corpses.items:
            raise Refused(
                f"{name} has items lying on its corpse: press Take them back first "
                "(a hardcore character has no corpse to pick up)"
            )
        return p, ch

    def op_set_hardcore(self, name: str, hardcore: bool) -> dict:
        """Switch a character between softcore and hardcore: only the status byte's hardcore bit changes (and,
        going hardcore, its 'died' bit is cleared); items, stash, mercenary, quests and title stay."""
        p, ch = self.hardcore_plan(name, hardcore)
        ch.hardcore = hardcore
        if hardcore:
            ch.died = False  # a softcore character that has died would otherwise be a dead hardcore one
        res = self._save_char(
            p, ch, "set_hardcore", {"name": name, "hardcore": hardcore}
        )
        kind, other = ("hardcore", "softcore") if hardcore else ("softcore", "hardcore")
        f = HC_STASH_FILE if hardcore else STASH_FILE
        res["notes"] = [
            f"{name} now uses the {kind} shared stash ({f}) and its stash gold; what lies in the {other} shared "
            f"stash stays there for {other} characters"
            + (
                "."
                if (self.save_dir / f).exists()
                else f", and the game makes {f} the first time a {kind} "
                "character opens its stash."
            )
        ]
        return res

    def corpse_plan(
        self, name: str
    ) -> tuple[Path, Character, list[Item], list[tuple[Item, str]], list[Item]]:
        """What corpse_take does, worked out on a fresh read of the file and not written: the path, the
        character with the items moved, the items worn again, the stored ones as (item, place) and the ones
        left on the corpse. The step's plan line (charview.describe) reads the same numbers. Refused as the
        operation is: no corpse items, or no room."""
        p, ch = self.load_char(name)
        lying = list(ch.corpses.items) if ch.corpses else []
        if not lying:
            raise Refused(f"{name} has no items lying on a corpse")
        items = ch.items.items
        # Wearing nothing now: the worn set the game saved goes back as it is. Corpses are read as one list,
        # so an item for a slot already filled, or one the other hand's item cannot be held with (a second
        # corpse's shield beside a two-handed weapon), is stored instead: the game refuses such a save.
        worn: list[Item] = []
        if not any(o.mode == MODE_EQUIPPED for o in items):
            for it in lying:
                taken = any(o.location == it.location for o in worn)
                if it.mode != MODE_EQUIPPED or taken:
                    continue
                # the other hand of the same weapon set, when `it` is held in a hand
                pair = next(
                    (h for h in sheetmod.HANDS.values() if it.location in h), ()
                )
                other = next((o for o in worn if o.location in pair), None)
                if not sheetmod.hands_misfit(self.tables, it, other, ch.class_id):
                    worn.append(it)
        items.extend(worn)

        def area(o: Item) -> int:
            d = self.tables.item(o.code)
            return d.width * d.height if d else 1

        places = [parse_where("inventory"), parse_where("stash")]
        stored: list[tuple[Item, str]] = []
        full: list[Item] = []
        rest = [o for o in lying if all(o is not w for w in worn)]
        # largest first, as _evict_cube_items does
        for it in sorted(rest, key=lambda o: -area(o)):
            try:
                c = self._place_first(items, it, places, ch.class_id, None, None, False)
            except Refused:
                full.append(it)
                continue
            items.append(it)
            stored.append((it, c.label))
        if full and (len(ch.corpse_heads) != 1 or not (worn or stored)):
            raise Refused(
                f"no room for {len(full)} of the {len(lying)} corpse item{'s' if len(lying) != 1 else ''}: "
                "make room in the inventory or stash first"
            )
        return p, ch, worn, stored, [o for o in lying if any(o is x for x in full)]

    def op_corpse_take(self, name: str) -> dict:
        """Take back what a character wore when it died (the items on its corpse). A character that wears
        nothing now gets them back on the slots the game saved; otherwise, and for any item not saved as worn,
        they go into the inventory, else the stash. One that finds no room stays on the corpse. The 'died' bit
        is not touched."""
        p, ch, worn, stored, left = self.corpse_plan(name)
        ch.set_corpse_items(left)
        res = self._save_char(p, ch, "corpse_take", {"name": name})
        said = [o.describe(self.tables, rolls=False)["name"] for o in worn]
        res.update(
            worn=said,
            left=len(left),
            stored=[
                {"item": o.describe(self.tables, rolls=False)["name"], "to": lbl}
                for o, lbl in stored
            ],
        )
        return res

    def op_set_stats(self, name: str, **stats: int) -> dict:
        """Set stats. Raising or lowering vitality or energy moves max life, stamina and mana by what the game's
        stat points give per point (see attr_pools), and the current value rises by the same amount. An explicit
        maxhp, hitpoints, maxstamina, stamina, maxmana or mana in the same call replaces only that number."""
        allowed = {
            "strength",
            "dexterity",
            "vitality",
            "energy",
            "statpts",
            "newskills",
            "hitpoints",
            "maxhp",
            "mana",
            "maxmana",
            "stamina",
            "maxstamina",
        }
        bad = set(stats) - allowed
        if bad or not stats:
            raise Refused(f"settable stats: {', '.join(sorted(allowed))}")
        p, ch = self.load_char(name)
        for k, v in stats.items():
            old = ch.get_stat(k)
            ch.set_stat(k, int(v))
            if (
                k in _POOLS_BY_STAT
            ):  # max life/stamina/mana follow, unless the caller gave that number itself
                attr_pools(ch, k, old, int(v), set(stats))
        return self._save_char(p, ch, "set_stats", {"name": name, **stats})

    def op_set_skills(
        self, name: str, skills: dict | None = None, all_to: int | None = None
    ) -> dict:
        p, ch = self.load_char(name)
        if all_to is not None:
            # a number for every skill reaches the tree's skills; 0 clears the off-tree slots too
            on = {sid for sid, _ in ch.tables.tree_skills(ch.class_id)}
            for s in ch.skills_view():
                if s["id"] in on or not int(all_to):
                    ch.set_skill(s["id"], int(all_to))
        for k, v in (skills or {}).items():
            ch.set_skill(int(k) if str(k).isdigit() else k, int(v))
        return self._save_char(p, ch, "set_skills", {"name": name})

    _RESPEC_BASE = (
        ("strength", "str"),
        ("dexterity", "dex"),
        ("vitality", "vit"),
        ("energy", "int"),
    )

    def _respec(
        self, ch: Character, skills: bool, stats: bool, lower: dict | None
    ) -> dict:
        """What the game's respec does, on the loaded character: `skills` zeroes every hard skill point and adds
        them to newskills; `stats` sets the four attributes to the class's CharStats base and adds the difference
        to statpts; `lower` ({stat: n}) takes n off a stat, never below its base, and adds what came off to statpts.
        Life, mana and stamina lose what the removed vitality and energy gave (CharStats LifePerVitality,
        StaminaPerVitality, ManaPerMagic, as in the armory import). Returns {"skill_points", "stat_points",
        "stats": {stat: (old, new)}, "life": (old, new), "mana": (old, new)}: max life and mana, whole numbers."""
        lower = lower or {}
        names = {s for s, _ in self._RESPEC_BASE}
        bad = set(lower) - names
        if bad or any(
            not isinstance(v, int) or isinstance(v, bool) or v < 1
            for v in lower.values()
        ):
            raise Refused(
                "lower takes strength, dexterity, vitality or energy, each by a whole number above 0"
            )
        if not (skills or stats or lower):
            raise Refused("say skills, stats or what to lower")
        out: dict = {"skill_points": 0, "stat_points": 0, "stats": {}}
        was = (ch.get_stat("maxhp"), ch.get_stat("maxmana"))
        if skills:
            spent = sum(int(s["points"]) for s in ch.skills_view())
            for s in ch.skills_view():
                if s["points"]:
                    ch.set_skill(s["id"], 0)
            top_sk = (1 << ch.tables.stat("newskills").csv_bits) - 1
            have_sk = ch.get_stat("newskills")
            new_sk = min(have_sk + spent, top_sk)
            ch.set_stat("newskills", new_sk)
            out["skill_points"] = spent
            if have_sk + spent > top_sk:
                out["skill_points_added"] = new_sk - have_sk
                out["skill_points_cap"] = top_sk
        cs = ch.tables.charstat(ch.class_id)
        for stat, col in self._RESPEC_BASE:
            if not stats and stat not in lower:
                continue
            base, cur = int(cs[col]), ch.get_stat(stat)
            new = base if stats else max(base, cur - lower[stat])
            off = max(cur - new, 0)
            if not off:
                continue
            ch.set_stat(stat, new)
            out["stat_points"] += off
            out["stats"][stat] = (cur, new)
            attr_pools(ch, stat, cur, new)
        if out["stat_points"]:
            top_st = (1 << ch.tables.stat("statpts").csv_bits) - 1
            have_st = ch.get_stat("statpts")
            new_st = min(have_st + out["stat_points"], top_st)
            ch.set_stat("statpts", new_st)
            if have_st + out["stat_points"] > top_st:
                out["stat_points_added"] = new_st - have_st
                out["stat_points_cap"] = top_st
        out["life"], out["mana"] = (
            (was[0], ch.get_stat("maxhp")),
            (was[1], ch.get_stat("maxmana")),
        )
        return out

    def op_respec(
        self,
        name: str,
        skills: bool = False,
        stats: bool = False,
        lower: dict | None = None,
    ) -> dict:
        """The game's respec, or part of it: see _respec. The points taken off come back as points to spend."""
        p, ch = self.load_char(name)
        got = self._respec(ch, _bool(skills, "skills"), _bool(stats, "stats"), lower)
        return {**self._save_char(p, ch, "respec", {"name": name}), "refund": got}

    def op_respec_preview(
        self,
        name: str,
        skills: bool = False,
        stats: bool = False,
        lower: dict | None = None,
    ) -> dict:
        """What op_respec would give back, worked out on the loaded character and never written."""
        _, ch = self.load_char(name)
        return {
            "refund": self._respec(
                ch, _bool(skills, "skills"), _bool(stats, "stats"), lower
            )
        }

    def op_set_gold(
        self, name: str, gold: int | None = None, stash_gold: int | None = None
    ) -> dict:
        """Gold carried goes into the character file. Stash gold goes into the shared stash file: PD2's
        loader replaces the character file's goldbank (stat 15) with the shared stash's gold, and its save
        writes goldbank as 0 (D522.1, brain stash-gold-kept-in-the-shared-stash-file). A hardcore
        character's is pd2_hc_shared.stash's (D599.1, brain hardcore-shared-stash-file)."""
        p, ch = self.load_char(name)
        if gold is None and stash_gold is None:
            raise Refused("give gold and/or stash_gold")
        writes: list[tuple[Path, bytes]] = []
        if gold is not None:
            g = int(gold)
            top = (1 << ch.tables.stat("gold").csv_bits) - 1
            if not 0 <= g <= top:
                raise Refused(
                    f"gold carried must be 0 to {top:,} (the most a save file holds; PD2 caps carried "
                    f"gold at 5,000,000 in play, and stash gold holds up to 2,147,483,647)"
                )
            ch.set_stat("gold", g)
            writes.append((p, ch.to_bytes()))
        shared = None
        if stash_gold is not None:
            sp, st = self.load_stash(hardcore=ch.hardcore)
            st.require_mapped()
            try:
                st.gold = int(stash_gold)
            except ValueError as e:
                raise Refused(f"stash gold: {e}") from e
            writes.append((sp, st.to_bytes()))
            shared = st.gold
        res = self._commit(writes, "set_gold", {"name": name})
        res["character"] = self._char_summary(ch)
        if shared is not None:
            res["shared_stash_gold"] = shared
            kind = "hardcore" if ch.hardcore else "softcore"
            res["notes"] = [
                f"PD2 keeps stash gold in the {kind} shared stash ({sp.name}): every {kind} "
                f"character's stash now holds {shared:,}."
            ]
        return res

    @staticmethod
    def _diff(d) -> int:
        try:
            return DIFFICULTIES.index(str(d).lower())
        except ValueError as e:
            raise Refused("difficulty must be normal, nightmare or hell") from e

    @staticmethod
    def _quest_list(quests) -> list[tuple[int, int]] | None:
        """[{"act": 1-5, "quest": 1-6}, ...] -> [(act index, quest index)]; None when not given."""
        if quests is None:
            return None
        if not isinstance(quests, list) or not quests or len(quests) > 27:
            raise Refused("quests must be a list of 1-27 quests")
        out = []
        for q in quests:
            if (
                not isinstance(q, dict)
                or set(q) != {"act", "quest"}
                or not all(
                    isinstance(q[k], int) and not isinstance(q[k], bool) for k in q
                )
            ):
                raise Refused('each quest is {"act": 1-5, "quest": 1-6}')
            if not 1 <= q["act"] <= 5 or not 1 <= q["quest"] <= 6:
                raise Refused("act 1-5, quest 1-6")
            if (q["act"] - 1, q["quest"] - 1) not in out:
                out.append((q["act"] - 1, q["quest"] - 1))
        return out

    @staticmethod
    def _act_list(acts) -> list[int]:
        if acts == "all":
            return list(range(5))
        if not (
            isinstance(acts, list)
            and acts
            and all(
                isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 5
                for x in acts
            )
        ):
            raise Refused('acts must be "all" or a list of act numbers 1-5')
        return sorted({x - 1 for x in acts})

    def op_set_quests(
        self,
        name: str,
        difficulty: str,
        acts: list[int] | str = "all",
        done: bool = True,
        quests: list[dict] | None = None,
    ) -> dict:
        """Every quest of `difficulty` (or of `acts`, or just `quests`: [{"act": 1-5, "quest": 1-6}]) done or
        not done, with the quest rewards the game gives (Den of Evil's skill point, Radament's book read...)."""
        p, ch = self.load_char(name)
        a, only = self._act_list(acts), self._quest_list(quests)
        try:
            got = ch.set_quests(self._diff(difficulty), a, _bool(done, "done"), only)
        except ValueError as e:
            raise Refused(str(e)) from e
        return {**self._save_char(p, ch, "set_quests", {"name": name}), "rewards": got}

    def op_quest_reward_preview(
        self,
        name: str,
        op: str,
        difficulty: str,
        done: bool = True,
        acts: list[int] | str = "all",
        quests: list[dict] | None = None,
    ) -> dict:
        """What a set_quests (as op_set_quests takes it) or set_progress would add to or take from the character
        in quest rewards, worked out on the loaded character and never written: {"rewards": {kind: amount}}."""
        _, ch = self.load_char(name)
        if op == "set_progress":
            if difficulty not in ("normal", "nightmare", "hell", "done"):
                raise Refused("difficulty must be normal, nightmare, hell or done")
            return {"rewards": ch.set_progress(difficulty)}
        if op == "set_quests":
            try:
                return {
                    "rewards": ch.set_quests(
                        self._diff(difficulty),
                        self._act_list(acts),
                        _bool(done, "done"),
                        self._quest_list(quests),
                    )
                }
            except ValueError as e:
                raise Refused(str(e)) from e
        raise Refused("op must be set_quests or set_progress")

    def op_set_quest_states(
        self, name: str, difficulty: str, quests: list[dict]
    ) -> dict:
        """Per-quest edit, like ticking quests in the quest log: each entry is
        {"act": 1-5, "quest": 1-6, "state": "not_started" | "pending" | "done",
         "extras": {"book": "read" | "unread", "scroll": "none" | "unread" | "read"}}
        (extras optional). All entries go into one write (one backup)."""
        if not isinstance(quests, list) or not quests or len(quests) > 64:
            raise Refused("quests must be a list of 1-64 quest changes")
        p, ch = self.load_char(name)
        d = self._diff(difficulty)
        seen = set()
        for q in quests:
            if not isinstance(q, dict) or set(q) - {"act", "quest", "state", "extras"}:
                raise Refused(
                    'each quest change is {"act", "quest", "state"} with optional "extras"'
                )
            act, quest = q.get("act"), q.get("quest")
            if not all(
                isinstance(x, int) and not isinstance(x, bool) for x in (act, quest)
            ):
                raise Refused("act and quest must be numbers (act 1-5, quest 1-6)")
            if (act, quest) in seen:
                raise Refused(f"act {act} quest {quest} is given twice")
            seen.add((act, quest))
            ch.set_quest_state(d, act - 1, quest - 1, q.get("state"), q.get("extras"))
        return self._save_char(p, ch, "set_quest_states", {"name": name})

    def op_set_waypoints(
        self,
        name: str,
        difficulty: str,
        waypoints: list[int] | str = "all",
        on: bool = True,
    ) -> dict:
        p, ch = self.load_char(name)
        if waypoints != "all" and not (
            isinstance(waypoints, list) and all(isinstance(x, int) for x in waypoints)
        ):
            raise Refused('waypoints must be "all" or a list of waypoint numbers')
        nums = ch.waypoint_numbers() if waypoints == "all" else waypoints
        try:
            ch.set_waypoints(self._diff(difficulty), nums, _bool(on, "on"))
        except ValueError as e:
            raise Refused(str(e)) from e
        return self._save_char(p, ch, "set_waypoints", {"name": name})

    def op_set_progress(self, name: str, difficulty: str) -> dict:
        if difficulty not in ("normal", "nightmare", "hell", "done"):
            raise Refused("difficulty must be normal, nightmare, hell or done")
        p, ch = self.load_char(name)
        got = ch.set_progress(difficulty)
        return {
            **self._save_char(
                p, ch, "set_progress", {"name": name, "difficulty": difficulty}
            ),
            "rewards": got,
        }

    def op_clone(self, name: str, new_name: str) -> dict:
        """A second character made from `name` under `new_name`: everything copied as is
        (corpse, mercenary, golem, died marks), but every item in it gets a new id, as Copy to
        gives one item: its own, its mercenary's, its corpses' and the Iron Golem's item, with
        the jewels socketed in them. The .key/.ma0-.ma3/.map files are not copied: the game
        makes them again for the new name."""
        _, ch = self.load_char(name)
        dst = self._new_char_path(new_name)
        for it in ch.items.items:
            self._new_guid(it)
        ch.rewrite_tail_items(self._new_guid)
        if ch.merc_items is not None:
            merc = ch.merc_items.items
            for it in merc:
                self._new_guid(it)
            ch.set_merc_items(merc)
        ch.name = new_name
        res = self._save_char(dst, ch, "clone", {"name": name, "new_name": new_name})
        res["from"] = name
        return res

    def op_take_file_name(self, file: str) -> dict:
        """A save whose file was renamed (the name inside it is not the file's): write the file's name into it, so
        the game and BISburg open it. The file's name wins: the player chose it. Its .key/.ma0-.ma3/.map files are
        left alone; the game makes them again for the new name."""
        if (
            not isinstance(file, str)
            or any(s in file for s in "/\\:")
            or file in (".", "..")
            or not file.lower().endswith(".d2s")
        ):
            raise Refused("that save is no longer in the Save folder")
        found = next(
            (f for f in self.save_dir.glob("*.d2s") if f.name.lower() == file.lower()),
            None,
        )
        if found is None or not found.is_file():
            raise Refused("that save is no longer in the Save folder")
        p = self._confine(found)
        new = p.stem
        try:
            validate_name(new)
        except ValueError:
            raise Refused(
                f"{new!r} is not a name the game allows (2 to 15 letters, at most one - or _ in the "
                "middle): rename the file to such a name, or back to its old name"
            ) from None
        try:
            ch = Character.parse(p.read_bytes(), self.tables)
        except (SaveFormatError, ItemParseError, EOFError) as e:
            raise Refused(
                f"{p.name} does not parse with the installed PD2 tables (older season?): {e}"
            ) from e
        if ch.name.lower() == new.lower():
            raise Refused(f"{new} already has its file's name")
        old = ch.name
        ch.name = new
        res = self._save_char(p, ch, "take_file_name", {"name": new, "was": old})
        res["was"] = old
        return res

    def op_restore(
        self,
        name: str,
        backup: str,
        whole: bool = False,
        group: str | None = None,
        files: dict | None = None,
    ) -> dict:
        """Put back `name`'s file (a character, or "shared" for each shared stash) from a backup. With `whole`, every
        save file that backup holds goes back in one write, so an item its change moved between two files is neither
        lost nor doubled; a character no longer in the Save folder is not recreated but listed in "skipped".
        With `group`, every save file the backups of that press hold goes back the same way, each from its oldest
        copy (the file as it was just before the press); a file the press made (no copy) is left alone.
        With `files` (save file name -> backup id, Undo), each of those files goes back from its own backup, all
        in one write; see _restore_files."""
        bdir = (self.backup_dir / backup).resolve()
        if bdir.parent != self.backup_dir.resolve() or not bdir.is_dir():
            raise Refused(f"no backup {backup!r}")
        if sum((bool(whole), group is not None, files is not None)) > 1:
            raise Refused("give only one of whole, group or files")
        if files is not None:
            return self._restore_files(name, backup, files)
        if group is not None:
            if not isinstance(group, str) or not re.fullmatch(r"[0-9a-f]{8,32}", group):
                raise Refused(f"bad backup group {group!r}")
            members = self.group_backups({group})[group]
            if not members:
                raise Refused(f"no backups of the change {group}")
            return self._restore_from(
                name,
                [self.backup_dir / b for b in members],
                {"name": name, "backup": backup, "group": group},
                "that change",
            )
        if _bool(whole, "whole"):
            return self._restore_whole(name, backup, bdir)
        if name.lower() == "shared":  # each shared stash the backup holds (D599.3)
            srcs = [bdir / f for f in STASH_FILES if (bdir / f).exists()]
            if not srcs:
                raise Refused(f"backup {backup} has no {STASH_FILE}")
            return self._commit(
                [(self.save_dir / s.name, s.read_bytes()) for s in srcs],
                "restore",
                {"name": name, "backup": backup},
            )
        else:
            validate_name(name)
            matches = [f for f in bdir.glob("*.d2s") if f.stem.lower() == name.lower()]
            if not matches:
                raise Refused(f"backup {backup} has no file for {name}")
            src = matches[0]
            dst = self.save_dir / src.name
        if not src.exists():
            raise Refused(f"backup {backup} has no {src.name}")
        return self._commit(
            [(dst, src.read_bytes())], "restore", {"name": name, "backup": backup}
        )

    def _restore_whole(self, name: str, backup: str, bdir: Path) -> dict:
        return self._restore_from(
            name,
            [bdir],
            {"name": name, "backup": backup, "whole": True},
            f"backup {backup}",
        )

    def _restore_from(
        self, name: str, bdirs: list[Path], args: dict, where: str
    ) -> dict:
        """Every save file the backups `bdirs` (oldest first) hold, each from the first that holds it, in one write."""
        shared = name.lower() == "shared"
        if not shared:
            validate_name(name)
        here = {f.stem.lower(): f for f in self.save_dir.glob("*.d2s")}
        chars: dict[str, Path] = {}
        stashes: dict[str, Path] = {}
        for bdir in bdirs:
            for src in sorted(bdir.glob("*.d2s"), key=lambda f: f.name.lower()):
                validate_name(src.stem)
                chars.setdefault(src.stem.lower(), src)
            for f in STASH_FILES:
                if (bdir / f).exists():
                    stashes.setdefault(f, bdir / f)
        writes, skipped = [], []
        for src in sorted(chars.values(), key=lambda f: f.name.lower()):
            key = src.stem.lower()
            if (
                key not in here
            ):  # deleted from the Save folder since: never recreated by a restore
                skipped.append(src.stem)
                continue
            writes.append((here[key], src.read_bytes()))
        writes += [
            (self.save_dir / f, stashes[f].read_bytes())
            for f in STASH_FILES
            if f in stashes
        ]
        names = [p.name for p, _ in writes]
        if not (
            any(n in STASH_FILES for n in names)
            if shared
            else any(n.lower() == f"{name.lower()}.d2s" for n in names)
        ):
            if not shared and name.lower() in {s.lower() for s in skipped}:
                raise Refused(f"{name} is not in the Save folder; nothing was put back")
            raise Refused(
                f"{where} has no {STASH_FILE}"
                if shared
                else f"{where} has no file for {name}"
            )
        res = self._commit(writes, "restore", args)
        return {"backup": res["backup"], "files": res["files"], "skipped": skipped}

    def _restore_files(self, name: str, backup: str, files) -> dict:
        """Undo: each save file in `files` from its own backup, in one write, so all of it goes back or none does.
        A character no longer in the Save folder is listed in "skipped" and never recreated; a file its backup
        holds no copy of (the change made it) is listed in "no_copy" and left as it is, never deleted."""
        if not isinstance(files, dict) or not files or len(files) > 64:
            raise Refused("files must name 1 to 64 save files and their backups")
        root = self.backup_dir.resolve()
        here = {f.stem.lower(): f for f in self.save_dir.glob("*.d2s")}
        writes: list[tuple[Path, bytes]] = []
        skipped, no_copy = [], []
        for key, bid in files.items():
            if not isinstance(key, str) or not isinstance(bid, str):
                raise Refused("bad files to put back")
            bdir = (self.backup_dir / bid).resolve()
            if bdir.parent != root or not bdir.is_dir():
                raise Refused(f"no backup {bid!r}")
            if key in STASH_FILES:
                if (bdir / key).is_file():
                    writes.append((self.save_dir / key, (bdir / key).read_bytes()))
                else:
                    no_copy.append(key)
                continue
            stem = key[:-4]
            try:
                if not key.lower().endswith(".d2s"):
                    raise ValueError
                validate_name(stem)
            except ValueError:
                raise Refused(f"bad file to put back {key!r}") from None
            cur = here.get(stem.lower())
            if cur is None:  # deleted from the Save folder since: never recreated
                skipped.append(stem)
                continue
            copy = [f for f in bdir.glob("*.d2s") if f.stem.lower() == stem.lower()]
            if not copy:  # that press made the file: left as it is
                no_copy.append(key)
            elif all(p != cur for p, _ in writes):
                writes.append((cur, copy[0].read_bytes()))
        if not writes:
            words = {
                STASH_FILE: "the shared stash",
                HC_STASH_FILE: "the hardcore shared stash",
            }
            why = [f"{s} is not in the Save folder" for s in skipped]
            why += [
                f"the change made {words.get(k, k[:-4])}, it had no earlier copy"
                for k in no_copy
            ]
            raise Refused(NOTHING_BACK + "; ".join(why))
        res = self._commit(
            writes, "restore", {"name": name, "backup": backup, "files": files}
        )
        return {
            "backup": res["backup"],
            "files": res["files"],
            "skipped": skipped,
            "no_copy": no_copy,
        }

    def op_fix_socketed_gems(self, name: str | None = None) -> dict:
        """Write every gem and rune in a socket compact, in one character (`name`) or in every character and
        shared stash, so the game stops adding their Gems.txt mods again at each load
        (D-owner-2026-12-04-socketed-runes-compact.3). The stats such a gem or rune had piled up go with its
        stat list; Gems.txt still gives the item the same mods. Files with nothing to change are not written."""
        if name:
            files = [self._char_path(name)]
        else:
            files = sorted(self.save_dir.glob("*.d2s"), key=lambda f: f.name.lower())
            files += [
                self.save_dir / f for f in STASH_FILES if (self.save_dir / f).exists()
            ]
        fixed, skipped, backups = {}, {}, []
        for f in files:  # one write per file: a file the game check refuses does not hold up the others
            new, n = self._compact_fillers(f, f.read_bytes())
            if not n:
                continue
            try:
                res = self._commit([(f, new)], "fix_socketed_gems", {"name": f.stem})
            except GameRunning:
                raise
            except Refused as e:
                skipped[f.name] = str(e)
                continue
            fixed[f.name] = n
            backups.append(res["backup"])
        return {"fixed": fixed, "skipped": skipped, "backups": backups}

    # ------------------------------------------------------------ create
    def op_create(
        self,
        name: str,
        char_class: str,
        level: int = 1,
        difficulty: str = "normal",
        template: str | None = None,
    ) -> dict:
        t = self.tables
        try:
            cid = [c.lower() for c in CLASSES].index(char_class.lower())
        except ValueError as e:
            raise Refused(f"class must be one of {', '.join(CLASSES)}") from e
        dst = self._new_char_path(name)
        tpl = self._template_bytes(template)
        ch = Character.parse(tpl, t)
        if ch.level != 1:
            raise Refused("the template must be a level-1 character")
        ch.name = name
        self._make_class(ch, cid)
        if int(level) > 1:
            ch.set_level(int(level), grant_points=True)
        if difficulty != "normal":
            ch.set_progress(difficulty)
        return self._save_char(dst, ch, "create", {"name": name, "class": char_class})

    def op_new_character(
        self, name: str, char_class: str, level: int = 1, hardcore: bool = False
    ) -> dict:
        """An empty character to build on (bisburg.com's start page, D934.1): the shipped level-1 template only
        (never a character of the folder), turned into the class as `create` does, levelled with its points to
        spend, and the quests, waypoints and difficulty a character of that level plausibly has (newchar.plan,
        D934.2). Adds a character: the visit's cap counts it like an import."""
        t = self.tables
        if not isinstance(char_class, str):
            raise Refused(f"class must be one of {', '.join(CLASSES)}")
        try:
            cid = [c.lower() for c in CLASSES].index(char_class.lower())
        except ValueError as e:
            raise Refused(f"class must be one of {', '.join(CLASSES)}") from e
        if (
            isinstance(level, bool)
            or not isinstance(level, int)
            or not 1 <= level <= t.max_level()
        ):
            raise Refused(f"level must be 1-{t.max_level()}")
        if not isinstance(name, str):
            raise Refused("name must be text")
        hc = _bool(hardcore, "hardcore")
        dst = self._new_char_path(name)
        ch = Character.parse(self._template_bytes(None), t)
        if ch.level != 1:
            raise Refused("the template must be a level-1 character")
        ch.name = name
        if hc:
            ch.hardcore = True
        self._make_class(ch, cid)
        if level > 1:
            ch.set_level(level, grant_points=True)
        done = newchar.plan(t, level)
        newchar.apply(ch, done)
        # Normal Act II done: the game gives the Horadric Cube in that act, so the character has one too
        cube = self._give_cube(ch, random.getrandbits(32)) if done[0] >= 2 else None
        res = self._save_char(
            dst,
            ch,
            "new_character",
            {
                "name": name,
                "class": CLASSES[cid],
                "level": level,
                **({"hardcore": True} if hc else {}),
            },
        )
        res["progress"] = newchar.describe(done)
        res["cube"] = cube
        return res

    def _template_bytes(self, template: str | None) -> bytes:
        if template:
            return self._char_path(template).read_bytes()
        for f in (
            sorted(self.template_dir.glob("*.d2s"))
            if self.template_dir.exists()
            else []
        ):
            return f.read_bytes()
        raise Refused(
            "no level-1 template character: make one in the game, then "
            "pass template=<its name> (or put it in the templates folder)"
        )

    def _make_class(self, ch: Character, cid: int) -> None:
        """Turn a level-1 template into a fresh level-1 character of class cid,
        using the game's CharStats.txt (base stats, starting items)."""
        t = ch.tables
        cs = t.charstat(cid)
        ch.prefix[40] = cid
        n_skills = len(t.class_skills(cid))
        ch.prefix[42] = n_skills  # header: number of class skill bytes
        ch.skills = bytearray(n_skills)
        for off in range(56, 120, 4):  # skill hotkeys: unassigned
            ch.prefix[off : off + 4] = b"\xff\xff\x00\x00"
        for off in (120, 124, 128, 132):  # left/right (+swap) skill: attack
            ch.prefix[off : off + 4] = b"\0\0\0\0"
        ch.prefix[136:168] = b"\xff" * 32  # char-select look: the game redraws it
        ch.skills[:] = bytes(len(ch.skills))
        for stat in list(ch.attrs):
            ch.attrs.remove(stat)
        vals = {
            "strength": int(cs["str"]),
            "energy": int(cs["int"]),
            "dexterity": int(cs["dex"]),
            "vitality": int(cs["vit"]),
            "level": 1,
            "experience": 0,
        }
        life = int(cs["vit"]) + int(cs["hpadd"])
        vals.update(
            hitpoints=life,
            maxhp=life,
            mana=int(cs["int"]),
            maxmana=int(cs["int"]),
            stamina=int(cs["stamina"]),
            maxstamina=int(cs["stamina"]),
        )
        for k, v in vals.items():
            ch.set_stat(k, v)
        ch.items.items = []
        grid_items: list[Item] = []
        for i in range(1, 11):
            code = cs.get(f"item{i}", "0").strip()
            count = int(cs.get(f"item{i}count", "0") or 0)
            loc = cs.get(f"item{i}loc", "").strip().lower()
            if code in ("", "0") or count <= 0:
                continue
            for n in range(count):
                it = build_item(t, code, guid=random.getrandbits(32), starter=True)
                d = t.item(code)
                if loc in ("rarm", "larm"):
                    it.set_position(MODE_EQUIPPED, 4 if loc == "rarm" else 5, 0, 0, 0)
                elif (
                    d
                    and d.type in ("hpot", "mpot", "rpot", "spot", "apot", "wpot")
                    and n < 4
                ):
                    it.set_position(MODE_BELT, 0, n, 0, 0)
                else:
                    x, y = self._free_slot(
                        grid_items,
                        Container(MODE_STORED, PAGE_INVENTORY, 0, False, "inventory"),
                        it,
                        cid,
                    )
                    it.set_position(MODE_STORED, 0, x, y, PAGE_INVENTORY)
                    grid_items.append(it)
                ch.items.items.append(it)

    # ------------------------------------------------------------ armory import
    def _armory_build(self, data, name: str | None, difficulty: str, pd2tools=None):
        """(character, report, name) for an armory import; nothing written. `pd2tools`: pd2.tools'
        answer for the same name as the bot host trimmed it (D320.1), or None."""
        if not isinstance(data, dict):
            raise Refused("armory must be the armory's JSON object")
        if pd2tools is not None and not isinstance(pd2tools, dict):
            raise Refused("pd2tools must be an object")
        if difficulty not in ("normal", "nightmare", "hell", "done"):
            raise Refused("difficulty must be normal, nightmare, hell or done")
        src = data.get("character") if isinstance(data.get("character"), dict) else {}
        cls = src.get("class") if isinstance(src.get("class"), dict) else {}
        cid = cls.get("id")
        if (
            not isinstance(cid, int)
            or isinstance(cid, bool)
            or not 0 <= cid < len(CLASSES)
        ):
            raise Refused(
                f"the armory character's class {cls.get('name') or cid!r} is not known"
            )
        taken = self._names_not_free()
        wanted = name if name else armory_mod.legal_name(src.get("name", ""))
        validate_name(wanted)
        chosen = armory_mod.free_name(wanted, taken) if not name else wanted
        tpl = Character.parse(self._import_template(), self.tables)
        if tpl.level != 1:
            raise Refused("the template must be a level-1 character")
        tpl.name = chosen
        self._make_class(tpl, cid)
        try:
            ch, report = armory_mod.convert(
                self.tables, data, tpl, chosen, pd2tools=pd2tools
            )
        except armory_mod.ArmoryDataError as e:
            raise Refused(f"armory data not usable: {e}") from e
        if difficulty != "normal":
            self._import_progress(ch, report, difficulty)
        # the armory shows no Horadric Cube; the guid comes from the name, so a preview and the import of the
        # same input give the same bytes
        cube = self._give_cube(ch, zlib.crc32(chosen.lower().encode("utf-8")))
        if cube:
            report.setdefault("notes", []).append(
                f"A Horadric Cube is added to the {cube}: the armory does not show one, and without it nothing "
                "can be put in the cube."
            )
        report["name_taken"] = wanted.lower() in {n.lower() for n in taken}
        report["suggested_name"] = armory_mod.free_name(wanted, taken)
        return ch, report, chosen

    def _import_progress(self, ch: Character, report: dict, difficulty: str) -> None:
        """The quests and waypoints an import is given (set_progress), with the quest points paid once: the
        armory's sheet already holds the skill and stat points of the quests the online character finished
        (its spent and unspent points above what its level alone gives), so only the points it does not hold
        are added to spend."""
        cs = self.tables.charstat(ch.class_id)
        lvl = max(int(ch.level), 1)
        spent = sum(
            int(ch.get_stat(st)) - int(cs[col])
            for st, col in (
                ("strength", "str"),
                ("dexterity", "dex"),
                ("vitality", "vit"),
                ("energy", "int"),
            )
        )
        held = {
            "skill_points": sum(ch.skills) + int(ch.get_stat("newskills")) - (lvl - 1),
            "stat_points": spent + int(ch.get_stat("statpts")) - 5 * (lvl - 1),
        }
        got = ch.set_progress(difficulty)
        added = {}
        for kind, stat in (("skill_points", "newskills"), ("stat_points", "statpts")):
            twice = max(min(int(got.get(kind, 0)), held[kind]), 0)
            if twice:
                ch.set_stat(stat, int(ch.get_stat(stat)) - twice)
            added[kind] = int(got.get(kind, 0)) - twice
        what = {
            "nightmare": "every Normal quest and waypoint is set done (Nightmare is open)",
            "hell": "every Normal and Nightmare quest and waypoint is set done (Hell is open)",
            "done": "every quest and waypoint is set done in all three difficulties",
        }[difficulty]
        pts = [
            f"{n} {w}"
            for n, w in (
                (added["skill_points"], "skill"),
                (added["stat_points"], "stat"),
            )
            if n
        ]
        note = f"Quests and waypoints are not in the armory: {what}. " + (
            f"The quest points this sheet did not hold yet are added to spend: {' and '.join(pts)} points."
            if pts
            else "The sheet already holds the points those quests give, so none are added."
        )
        report["notes"] = [
            note
            if str(n).startswith("Quests and waypoints are not in the armory")
            else n
            for n in report.get("notes") or []
        ]
        if note not in report["notes"]:
            report["notes"].append(note)

    def _import_template(self) -> bytes:
        """The level-1 template: the templates folder, else the first untouched level-1 character in
        the Save folder (read only): level 1, nothing done in any difficulty (no quest word set, only
        the first waypoint), as the game makes a new character."""
        try:
            return self._template_bytes(None)
        except Refused:
            pass
        for f in sorted(self.save_dir.glob("*.d2s"), key=lambda p: p.stem.lower()):
            try:
                data = f.read_bytes()
                ch = Character.parse(data, self.tables)
            except Exception:
                continue
            if ch.level != 1 or ch.progression or ch.name.lower() != f.stem.lower():
                continue
            quests = ch.quests_view()
            if any(
                q["state"] != "not_started"
                for d in quests.values()
                for a in d
                for q in a["quests"]
            ):
                continue
            wps = ch.waypoints_view()
            if any(w["on"] for d in wps.values() for w in d[1:]):
                continue
            return data
        raise Refused(
            "no level-1 template character: make a new character in the game (any class, "
            "do not play it), or put one in the templates folder"
        )

    def op_import_preview(
        self,
        armory: dict,
        name: str | None = None,
        difficulty: str = "normal",
        pd2tools: dict | None = None,
    ) -> dict:
        """Convert an armory character in memory: the report, and the .d2s as it would be written
        (base64). Nothing is written; the same input gives the same bytes as import_character."""
        ch, report, chosen = self._armory_build(armory, name, difficulty, pd2tools)
        dst = self.save_dir / f"{chosen}.d2s"
        data, _ = self._compact_fillers(dst, ch.to_bytes())
        self._validate(dst, data)
        report.update(
            name=chosen,
            file=f"{chosen}.d2s",
            character=self._char_summary(ch),
            d2s=base64.b64encode(data).decode("ascii"),
            size=len(data),
        )
        return report

    def op_link_card(self, armory: dict, pd2tools: dict | None = None) -> dict:
        """A shared link's preview card (D907.2): the few numbers bisburg.com's link preview names, read from
        the sheet of the armory character exactly as the link's import makes it (import_character with its
        defaults, then the file read back), so the card says nothing the link's page does not show. Nothing
        is written. The main skill: of the skills with a damage line, the most hard points, then the most
        damage per hit (its line's average at 0% resistance), then the sheet's order; a build without a damage
        line: the most hard points. The speed shown is IAS when that skill is a weapon attack, else FCR."""
        ch, _report, _chosen = self._armory_build(armory, None, "normal", pd2tools)
        return self._card(Character.parse(ch.to_bytes(), self.tables))

    def _card(self, ch: Character) -> dict:
        """op_link_card's numbers of one character as its file reads (also a saved build's card, D932.9)."""
        try:
            sh = self._sheet_with_party(
                ch, self._merc_party(ch), options=self._sheet_options(None, None)
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e

        def per_hit(d: dict) -> float:
            lo, hi = (d.get("physical") or [0, 0])[:2]
            for v in (d.get("elements") or {}).values():
                lo, hi = lo + (v.get("min") or 0), hi + (v.get("max") or 0)
            return (lo + hi) / 2

        dmg: dict = {}
        for d in (sh.get("damage_per_hit") or {}).get("skills") or []:
            if isinstance(d, dict) and d.get("skill") not in dmg:
                dmg[d.get("skill")] = (d.get("kind"), per_hit(d))
        rows = [
            s
            for s in sh.get("skills") or []
            if isinstance(s, dict) and (s.get("hard") or 0) > 0
        ]
        main = None
        if rows:
            main = min(
                enumerate(rows),
                key=lambda p: (
                    p[1].get("skill") not in dmg,
                    -(p[1].get("hard") or 0),
                    -dmg.get(p[1].get("skill"), (None, 0))[1],
                    p[0],
                ),
            )[1]
        kind = dmg.get(main["skill"], (None, 0))[0] if main else None
        speed_key = "ias" if kind in CARD_ATTACK_KINDS else "fcr"
        vit, res = sh.get("vitals") or {}, sh.get("resistances") or {}
        return {
            "name": sh.get("name"),
            "class": sh.get("class"),
            "level": sh.get("level"),
            "skill": main
            and {
                "name": main.get("skill"),
                "level": main.get("level"),
                "hard": main.get("hard"),
            },
            "life": (vit.get("life") or {}).get("value"),
            "mana": (vit.get("mana") or {}).get("value"),
            "speed": {
                "stat": speed_key,
                "value": ((sh.get("speed") or {}).get(speed_key) or {}).get("value"),
            },
            "resists": {
                k: (
                    (((res.get(k) or {}).get("by_difficulty") or {}).get("hell")) or {}
                ).get("value")
                for k in ("fire", "cold", "lightning", "poison")
            },
        }

    def op_import_character(
        self,
        armory: dict,
        name: str,
        difficulty: str = "normal",
        pd2tools: dict | None = None,
    ) -> dict:
        """Write an armory character as a new single-player character `name` (never over an
        existing one: the refusal names a free name)."""
        dst = self._char_path(name, must_exist=False)
        taken = self._names_not_free()
        if dst.exists() or name.lower() in {n.lower() for n in taken}:
            free = armory_mod.free_name(name, taken)
            if name.upper() in WINDOWS_NAMES:
                raise Refused(
                    f"{name} is a name Windows keeps for itself; a free name is {free}"
                )
            if not dst.exists() and self.has_backups(f"{name}.d2s"):
                raise Refused(
                    f"BISburg keeps copies of a deleted character called {name}, which "
                    f"Backups would put back over this one; a free name is {free}"
                )
            raise Refused(f"{dst.name} already exists; a free name is {free}")
        ch, report, chosen = self._armory_build(armory, name, difficulty, pd2tools)
        res = self._save_char(
            dst,
            ch,
            "import_character",
            {
                "name": chosen,
                "from": str((armory.get("character") or {}).get("name", ""))[:20],
            },
        )
        res.update(
            {
                k: report[k]
                for k in ("source", "counts", "gaps", "changed", "notes", "pd2tools")
                if k in report
            }
        )
        return res

    # ------------------------------------------------------------ file import (Forge #188)
    def _check_upload_d2s(self, fname: str, data: bytes) -> Character:
        """Another player's .d2s, checked in full before anything is written: header, save version,
        size and checksum, the installed build's tables (class skills, every item), that it
        re-serialises to itself, the game check, and the mercenary's type."""
        if len(data) < 16 or data[:4] != D2S_MAGIC.to_bytes(4, "little"):
            raise Refused(f"{fname} is not a Diablo II character file")
        ver = int.from_bytes(data[4:8], "little")
        if ver != VERSION_D2S:
            if ver > VERSION_D2S:
                raise Refused(
                    f"{fname} is save version {ver:#x}: a Diablo II: Resurrected character. "
                    "D2R saves are laid out differently; PD2 cannot load them."
                )
            raise Refused(
                f"{fname} is save version {ver:#x}, from Diablo II before 1.10; "
                f"PD2 reads version {VERSION_D2S:#x} only."
            )
        try:
            ch = Character.parse(data, self.tables)
        except (SaveFormatError, ItemParseError, EOFError, IndexError, ValueError) as e:
            raise Refused(
                f"{fname} does not load with the PD2 build installed here ({e}). It may be from "
                "plain Diablo II, another mod, or a newer PD2 build; nothing was written."
            ) from e
        if ch.to_bytes() != data:
            raise Refused(
                f"{fname} does not re-serialise to itself, so parts of it are not understood; "
                "nothing was written"
            )
        tail = bundler.pd_tail_problem(ch.pd_tail)
        if tail:
            raise Refused(f"{fname}: {tail}; nothing was written")
        problems = gamecheck.character_problems(ch, self.tables)
        if problems:
            raise Refused(
                f"{fname}: the game would not load it: " + "; ".join(problems[:4])
            )
        types = mercmod.types(self.tables)
        hdr = mercmod.header(ch.prefix)
        if types and hdr["seed"] and hdr["id"] not in types:
            raise Refused(
                f"{fname}: the mercenary's type id {hdr['id']} is not in this build's Hireling.txt"
            )
        return ch

    def _upload_build(self, files, name: str | None) -> tuple[Character, dict]:
        try:
            up = bundler.unpack_upload(files)
        except bundler.BundleError as e:
            raise Refused(str(e)) from e
        fname, data = up["character"]
        ch = self._check_upload_d2s(fname, data)
        t = self.tables
        sources: list[tuple[str, Item]] = []
        left: list[dict] = []
        sent = [fname]
        if up["pd2_shared"]:
            sname, sdata = up["pd2_shared"]
            want_stash = HC_STASH_FILE if ch.hardcore else STASH_FILE
            if sname.lower() != want_stash:
                mode = "hardcore" if ch.hardcore else "softcore"
                other = "softcore" if ch.hardcore else "hardcore"
                raise Refused(
                    f"{sname}: {fname} is a {mode} character, which uses {want_stash} "
                    f"({sname} is for {other} characters)"
                )
            try:
                st = SharedStash.parse(sdata, t)
            except (
                SaveFormatError,
                ItemParseError,
                EOFError,
                IndexError,
                ValueError,
            ) as e:
                raise Refused(
                    f"{sname} does not load with the PD2 build installed here: {e}"
                ) from e
            if st.to_bytes() != sdata:
                raise Refused(
                    f"{sname} does not re-serialise to itself; nothing was written"
                )
            problems = gamecheck.stash_problems(st, t)
            if problems:
                raise Refused(
                    f"{sname}: the game would not load it: " + "; ".join(problems[:4])
                )
            sources += [
                (f"their shared tab {it.location}", it) for it in st.items.items
            ]
            where = (
                "their PD2 hardcore shared stash"
                if ch.hardcore
                else "their PD2 shared stash"
            )
            left += [
                dict(x, **{"from": where})
                for x in self._counters_left(st, hardcore=ch.hardcore)
            ]
            sent.append(sname)
        for kind in ("plugy_personal", "plugy_shared"):
            if up[kind]:
                pname, pdata = up[kind]
                try:
                    ps = bundler.parse_plugy(pdata, t)
                except bundler.BundleError as e:
                    raise Refused(f"{pname}: {e}") from e
                if ps.kind != ("personal" if kind == "plugy_personal" else "shared"):
                    raise Refused(
                        f"{pname}: the file name says PlugY {kind.split('_')[1]} stash, "
                        f"the contents are a {ps.kind} one"
                    )
                sources += ps.items()
                if ps.gold:
                    left.append(
                        self._gold_left(ps.gold, f"their PlugY shared stash ({pname})")
                    )
                sent.append(pname)
        taken = self._names_not_free()
        wanted = name if name else ch.name
        validate_name(wanted)
        free = armory_mod.free_name(wanted, taken)
        if name and name.lower() in {n.lower() for n in taken}:
            if name.upper() in WINDOWS_NAMES:
                raise Refused(
                    f"{name} is a name Windows keeps for itself; a free name is {free}"
                )
            if not self._char_path(
                name, must_exist=False
            ).exists() and self.has_backups(f"{name}.d2s"):
                raise Refused(
                    f"BISburg keeps copies of a deleted character called {name}, which "
                    f"Backups would put back over this one; a free name is {free}"
                )
            raise Refused(f"{name}.d2s already exists; a free name is {free}")
        report = {
            "original_name": ch.name,
            "renamed": free != ch.name,
            "sent": sent,
            "ignored": up["ignored"],
            "item_formats": {
                str(k): v for k, v in sorted(self._item_formats(ch).items())
            },
            "save_version": f"{VERSION_D2S:#x}",
        }
        ch.name = free
        carried, unplaced = self._carry(ch, sources)
        report.update(
            name=free, file=f"{free}.d2s", carried=carried, left_behind=unplaced + left
        )
        return ch, report

    def op_import_file_preview(self, files: dict, name: str | None = None) -> dict:
        """Read-only: check another player's files and show what import_file would write (the
        .d2s as base64); nothing is written."""
        ch, report = self._upload_build(files, name)
        dst = self.save_dir / report["file"]
        data, _ = self._compact_fillers(dst, ch.to_bytes())
        self._validate(dst, data)
        report.update(
            character=self._char_summary(ch),
            size=len(data),
            d2s=base64.b64encode(data).decode("ascii"),
        )
        return report

    def op_import_file(self, files: dict, name: str | None = None) -> dict:
        """Another player's .d2s (with their PD2 shared stash or PlugY pages, or the zip pd2bot
        exports) as a new single-player character. Never over an existing one: without `name` a taken
        name gets _II, _III...; a taken `name` is refused. Items from the stash files go into the new
        character where they fit (their stash files are never written here). Written by _commit."""
        ch, report = self._upload_build(files, name)
        dst = self._new_char_path(report["name"])
        res = self._save_char(
            dst, ch, "import_file", {"name": report["name"], "sent": report["sent"]}
        )
        res.update(
            {
                k: report[k]
                for k in (
                    "original_name",
                    "renamed",
                    "carried",
                    "left_behind",
                    "item_formats",
                    "sent",
                    "ignored",
                )
            }
        )
        return res

    # ------------------------------------------------------------ items
    def _free_slot(
        self,
        items: list[Item],
        c: Container,
        it: Item,
        class_id: int = 0,
        want: tuple[int, int] | None = None,
    ) -> tuple[int, int]:
        t = self.tables
        gw, gh = t.grid(c.page, class_id)
        d = t.item(it.code)
        w, h = (d.width, d.height) if d else (1, 1)
        taken = set()
        for o in items:
            if o is it or o.mode != MODE_STORED or o.page != c.page:
                continue
            if c.in_stash_file and o.location != c.location:
                continue
            od = t.item(o.code)
            ow, oh = (od.width, od.height) if od else (1, 1)
            for dx in range(ow):
                for dy in range(oh):
                    taken.add((o.x + dx, o.y + dy))

        def fits(x: int, y: int) -> bool:
            return (
                0 <= x
                and 0 <= y
                and x + w <= gw
                and y + h <= gh
                and all(
                    (x + dx, y + dy) not in taken for dx in range(w) for dy in range(h)
                )
            )

        if want is not None:
            if not fits(*want):
                raise Refused(f"no room for a {w}x{h} item at {want} in the {c.label}")
            return want
        if (
            c.mode == MODE_STORED
            and c.page == PAGE_INVENTORY
            and t.is_type(it.code, "char")
        ):
            # a charm counts only with its top cell in rows 4-7 (D495.1), so it goes there when it fits;
            # else the first free cell, and the op's notes say it will not count (D602.1)
            for y in range(sheetmod.CHARM_FIRST_ROW, gh):
                for x in range(gw):
                    if fits(x, y):
                        return x, y
        for y in range(gh):
            for x in range(gw):
                if fits(x, y):
                    return x, y
        raise Refused(f"no room for a {w}x{h} item in the {c.label}")

    def _charm_note(self, it: Item) -> str | None:
        """The note for a charm placed where PD2 does not count it (rows 0-3 of the inventory, D602.1)."""
        if (
            it.mode == MODE_STORED
            and it.page == PAGE_INVENTORY
            and self.tables.is_type(it.code, "char")
            and not self.tables.is_type(it.code, "chap")
            and not sheetmod._in_charm_rows(it)
        ):
            name = it.describe(self.tables, rolls=False).get("name") or it.code.strip()
            return (
                f"{name} is in inventory row {it.y} ({it.x},{it.y}): a charm counts only in rows "
                f"{sheetmod.CHARM_FIRST_ROW}-7 (the bottom four), so it gives nothing there"
            )
        return None

    def _charm_notes(self, res: dict, placed: list[Item]) -> None:
        notes = [n for n in dict.fromkeys(self._charm_note(it) for it in placed) if n]
        if notes:
            res["notes"] = (res.get("notes") or []) + notes

    def _owner(self, owner: str):
        hc = stash_owner(owner)
        if hc is not None:
            p, st = self.load_stash(hc)
            return p, st, st.items.items, 0
        p, ch = self.load_char(owner)
        return p, ch, ch.items.items, ch.class_id

    def _owner_for_write(self, owner: str):
        p, obj, items, cid = self._owner(owner)
        if isinstance(obj, SharedStash):
            obj.require_mapped()
        return p, obj, items, cid

    def _find(self, items: list[Item], key: str) -> Item:
        for it, k in zip(items, item_keys(items)):
            if k == key:
                return it
        raise Refused(
            f"item {key} not found (it may have changed in the game; list items again)"
        )

    def _belt_slot(self, items: list[Item], it: Item, want: int | None) -> int:
        """The first free belt slot for `it` (or slot `want`): only a Beltable item (ItemTypes.txt), only
        as many slots as the worn belt has (Belts.txt numboxes; D444.3)."""
        t = self.tables
        if not t.beltable(it.code):
            raise Refused(
                f"{it.describe(t, rolls=False)['name']} does not go in the belt (only potions and scrolls do)"
            )
        worn = next(
            (
                o
                for o in items
                if o.mode == MODE_EQUIPPED and o.location == EQUIP_SLOTS.index("belt")
            ),
            None,
        )
        boxes = t.belt_boxes(worn.code if worn else None)
        if boxes is None:
            raise Refused(
                "the tables in use have no Belts.txt, so the belt's size is not known"
            )
        taken = {o.x for o in items if o.mode == MODE_BELT and o is not it}
        free = [n for n in range(boxes) if n not in taken]
        if want is not None:
            if want not in free:
                raise Refused(
                    f"belt slot {want} is not free (the belt has {boxes} slots)"
                )
            return want
        if not free:
            raise Refused(f"no room in the belt (all {boxes} slots full)")
        return free[0]

    def _evict_belt_overflow(self, ch: Character) -> list[tuple[Item, str]]:
        """Move upper-row belt items (slot >= worn belt capacity) into the character's grids."""
        belt_loc = EQUIP_SLOTS.index("belt")
        worn = next(
            (
                o
                for o in ch.items.items
                if o.mode == MODE_EQUIPPED and o.location == belt_loc
            ),
            None,
        )
        boxes = self.tables.belt_boxes(worn.code if worn else None)
        if boxes is None:
            return []
        overflow = sorted(
            [o for o in ch.items.items if o.mode == MODE_BELT and o.x >= boxes],
            key=lambda o: o.x,
        )
        if not overflow:
            return []
        places = [parse_where("inventory"), parse_where("stash")]
        if any(x.code.strip() == "box" for x in ch.items.items):
            places.append(parse_where("cube"))
        moved: list[tuple[Item, str]] = []
        for o in overflow:
            try:
                c = self._place_first(
                    ch.items.items, o, places, ch.class_id, None, None, False
                )
            except Refused as e:
                raise Refused(
                    f"no room in the {', '.join(p.label for p in places)} for {len(overflow)} "
                    f"belt item{'s' if len(overflow) != 1 else ''} from the belt's upper rows"
                ) from e
            moved.append((o, c.label))
        return moved

    def _evict_cube_items(self, ch: Character) -> list[tuple[Item, str]]:
        """Move the items stored inside the Horadric Cube into the character's inventory or stash once it
        has no cube left, since the game cannot open a cube page without one. Larger items are placed first;
        refused (before anything is written) when one finds no room."""
        if any(o.code.strip() == CUBE_CODE for o in ch.items.items):
            return []
        inside = [
            o for o in ch.items.items if o.mode == MODE_STORED and o.page == PAGE_CUBE
        ]
        if not inside:
            return []

        def area(o: Item) -> int:
            d = self.tables.item(o.code)
            return d.width * d.height if d else 1

        inside.sort(key=lambda o: (-area(o), o.y, o.x))
        places = [parse_where("inventory"), parse_where("stash")]
        moved: list[tuple[Item, str]] = []
        for o in inside:
            try:
                c = self._place_first(
                    ch.items.items, o, places, ch.class_id, None, None, False
                )
            except Refused as e:
                raise Refused(
                    f"no room in the inventory, stash for {len(inside)} item{'s' if len(inside) != 1 else ''} "
                    "from inside the Horadric Cube"
                ) from e
            moved.append((o, c.label))
        return moved

    def _cube_moved(self, res: dict, cube_moved: list[tuple[Item, str]]) -> None:
        """Name in `res` where each item from inside a lost Horadric Cube went (and any charm note)."""
        if cube_moved:
            res["cube_moved"] = [
                {"item": o.describe(self.tables, rolls=False)["name"], "to": lbl}
                for o, lbl in cube_moved
            ]
            self._charm_notes(res, [o for o, _ in cube_moved])

    def _place(
        self,
        items: list[Item],
        it: Item,
        c: Container,
        class_id: int,
        x: int | None,
        y: int | None,
        owner_is_stash: bool,
    ) -> None:
        if c.in_stash_file != owner_is_stash:
            raise Refused(_WRONG_KIND)
        if c.mode == MODE_BELT:
            it.set_position(
                MODE_BELT,
                0,
                self._belt_slot(items, it, int(x) if x is not None else None),
                0,
                PAGE_NONE,
            )
            return
        if c.page == PAGE_CUBE and it.code.strip() == "box":
            raise Refused("a Horadric Cube does not go inside the cube")
        if c.page == PAGE_CUBE and not any(o.code.strip() == "box" for o in items):
            raise Refused("that character has no Horadric Cube")
        want = (int(x), int(y)) if x is not None and y is not None else None
        px, py = self._free_slot(items, c, it, class_id, want)
        it.set_position(c.mode, c.location, px, py, c.page)

    def _give_cube(self, ch: Character, guid: int) -> str | None:
        """Put a Horadric Cube in ch's inventory, else its stash, when it has none; the place it went to, or
        None when it already has one or neither place has room (never refused for no room)."""
        items = ch.items.items
        if any(o.code.strip() == CUBE_CODE for o in items):
            return None
        it = build_item(self.tables, CUBE_CODE, guid=guid)
        try:
            c = self._place_first(
                items,
                it,
                [parse_where("inventory"), parse_where("stash")],
                ch.class_id,
                None,
                None,
                False,
            )
        except Refused:
            return None
        items.append(it)
        return c.label

    def op_item_add(
        self,
        owner: str,
        code: str,
        where: str = "inventory",
        quantity: int | None = None,
        sockets: int = 0,
        ethereal: bool = False,
        count: int = 1,
        x: int | None = None,
        y: int | None = None,
        fill: bool = False,
    ) -> dict:
        """Add `count` new copies of a plain item. `where`: one place, or several separated by commas
        ("belt, inventory"), each copy going to the first of them with room. `fill`: as many copies as
        the places have room for (at least one), instead of `count`. The result says where each went
        (`placed`: place -> copies), so a reply never names a place an item did not go to (D444.4). The
        Horadric Cube, the one quest item made: one, to a character that has none."""
        if str(code).strip() == CUBE_CODE and stash_owner(owner) is not None:
            raise Refused(
                "the Horadric Cube goes to a character's inventory or stash, not into a shared stash"
            )
        p, obj, items, cid = self._owner_for_write(owner)
        places = parse_places(where)
        if self.tables.item(code) is None:
            raise Refused(f"unknown item code {code!r} (use item_codes to search)")
        fill = _bool(fill, "fill")
        if not fill and not 1 <= int(count) <= 40:
            raise Refused("count must be 1-40")
        if (x is not None or y is not None) and len(places) > 1:
            raise Refused("x/y go with one place")
        if str(code).strip() == CUBE_CODE:
            if fill or int(count) != 1:
                raise Refused("a character needs only one Horadric Cube")
            if any(o.code.strip() == CUBE_CODE for o in items):
                raise Refused(f"{obj.name} already has a Horadric Cube")
        added, placed, why = [], {}, []
        limit = FILL_MAX if fill else int(count)
        while len(added) < limit:
            try:
                it = build_item(
                    self.tables,
                    code,
                    quantity=quantity,
                    sockets=int(sockets),
                    ethereal=_bool(ethereal, "ethereal"),
                    guid=random.getrandbits(32),
                )
            except ValueError as e:
                raise Refused(str(e)) from e
            for c in places:
                try:
                    self._place(items, it, c, cid, x, y, stash_owner(owner) is not None)
                except Refused as e:
                    if str(e) not in why:
                        why.append(str(e))
                    continue
                items.append(it)
                added.append(it)
                placed[c.label] = placed.get(c.label, 0) + 1
                break
            else:
                break
        if not added or (not fill and len(added) < limit):
            have = f"room for {len(added)} of {limit}: " if added else ""
            raise Refused(f"{have}{'; '.join(why)}" if why else "no room")
        res = self._commit(
            [(p, obj.to_bytes())],
            "item_add",
            {"owner": owner, "code": code, "where": where, "count": len(added)},
        )
        keys = item_keys(items)
        res["added"] = [keys[items.index(it)] for it in added]
        res["placed"] = placed
        res["count"] = len(added)
        self._charm_notes(res, added)
        if fill and why:
            res["full"] = why
        return res

    # ------------------------------------------------------------ item forge (DECISIONS 44)
    def op_forge_options(
        self,
        kind: str,
        query: str = "",
        base: str | None = None,
        ilvl: int | None = None,
        quality: str | None = None,
        id: int | None = None,
        limit: int = 50,
    ) -> dict:
        try:
            return forger.options(
                self.tables,
                str(kind),
                str(query or ""),
                base,
                ilvl,
                quality,
                id,
                int(limit),
            )
        except (forger.ForgeError, TypeError) as e:
            raise Refused(str(e)) from e

    def _forge(self, spec: dict, level: int | None = None) -> tuple[Item, dict, dict]:
        try:
            it, p = forger.build(self.tables, spec)
        except forger.ForgeError as e:
            raise Refused(str(e)) from e
        return it, p, it.describe(self.tables, level)

    def op_forge_preview(self, spec: dict, level: int | None = None) -> dict:
        """What forge_item would make, without writing anything."""
        _, p, d = self._forge(spec, None if level is None else int(level))
        res = {
            "item": d,
            "spec": p["spec"],
            "rolls": p["rolls"],
            "corruptions": p["corruptions"],
            "notes": p["notes"],
            "max_sockets": p["max_sockets"],
        }
        if p["desecrations"]:
            res["desecrations"] = p["desecrations"]
            res["desecration_odds"] = forger.DESECRATION_ODDS
            res["desecration_success"] = forger.desecration_success()
        return res

    def op_forge_item(
        self,
        owner: str,
        spec: dict,
        where: str = "inventory",
        x: int | None = None,
        y: int | None = None,
    ) -> dict:
        """Forge an item from a spec and put it in owner's inventory / stash / cube or a shared tab. `where`: one
        place, or several separated by commas, the item going to the first with room (`placed` says which)."""
        p, obj, items, cid = self._owner_for_write(owner)
        places = parse_places(where)
        it, plan, _ = self._forge(spec)
        c = self._place_first(
            items, it, places, cid, x, y, stash_owner(owner) is not None
        )
        items.append(it)
        res = self._commit(
            [(p, obj.to_bytes())], "forge_item", {"owner": owner, "spec": plan["spec"]}
        )
        level = None if isinstance(obj, SharedStash) else obj.level
        cls = None if isinstance(obj, SharedStash) else obj.class_id
        res["added"] = item_keys(items)[items.index(it)]
        res["item"] = it.describe(self.tables, level, class_id=cls)
        res["spec"] = plan["spec"]
        res["placed"] = {c.label: 1}
        self._charm_notes(res, [it])
        return res

    # ------------------------------------------------------------ item editor (DECISIONS 46)
    def _edit(
        self, owner: str, key: str, changes: dict | None, merc: bool, write: bool
    ):
        """Load the owner, find the item and work out the edited one. Returns (path, obj, the list the
        item is in, the list stored fillers come from and removed ones go to, class id, old item, plan,
        new item, character level for tooltips, taken fillers, unstacked stacks, placed removed fillers)."""
        _want(owner=(owner, str), key=(key, str))
        if changes is not None and not isinstance(changes, dict):
            raise Refused("changes must be an object")
        merc = _bool(merc, "merc")
        p, obj, items, cid = (self._owner_for_write if write else self._owner)(owner)
        shared = isinstance(obj, SharedStash)
        level = None if shared else obj.level
        store = items
        if merc:
            if shared:
                raise Refused("the shared stash has no mercenary")
            items = list(obj.merc_items.items) if obj.merc_items else []
            try:
                st = self._merc_state(obj, self._merc_types())
                level = st["level"] if st else None
            except Refused:
                level = None
        it = self._find(items, key)
        keys = item_keys(store)
        stored = {
            k: o for o, k in zip(store, keys) if o.mode == MODE_STORED and o is not it
        }
        try:
            pl = itemedit.plan(self.tables, it, changes, level, stored)
            new = itemedit.build(self.tables, it, pl)
        except (itemedit.EditError, forger.ForgeError) as e:
            raise Refused(str(e)) from e
        taken = {k: stored[k] for k in pl.taken}
        stacks = {k: stored[k] for k in pl.unstacked}
        placed_removed: list[tuple[Item, str]] = []
        if pl.removed and pl.changes.get("unsocket_to"):
            places = parse_places(pl.changes["unsocket_to"])
            drop = {id(o) for o in taken.values()}
            for k, n in pl.unstacked.items():
                o = stacks[k]
                if (itemedit.decode(o, self.tables).quantity or 0) - n <= 0:
                    drop.add(id(o))
            work_store = [new if o is it else o for o in store if id(o) not in drop]
            for ch in pl.removed:
                out = self._unsocketed_item(ch)
                c = self._place_first(work_store, out, places, cid, None, None, shared)
                work_store.append(out)
                placed_removed.append((out, c.label))
        return (
            p,
            obj,
            items,
            store,
            cid,
            it,
            pl,
            new,
            level,
            taken,
            stacks,
            placed_removed,
        )

    def _unsocketed_item(self, ch: Item) -> Item:
        """What comes out of a socket as a loose item. A gem or rune is made new and plain (one, no stat list,
        not compact): a socketed one may be compact or carry the stats the game adds in a socket, which a loose
        one never has, and those would keep it off a shared-stash counter and out of the item editor. A jewel
        keeps its own bytes (affixes, rare name, unique id), read again so nothing is shared with the parent."""
        t = self.tables
        if is_gem_or_rune(t, ch):
            d = t.item(ch.code)
            return build_item(
                t,
                ch.code,
                quantity=1 if d and d.stackable and not d.compactsave else None,
                guid=random.getrandbits(32),
            )
        return parse_item(bytes(ch.raw), 0, t)[0]

    def _edit_set_lists(
        self, obj, merc: bool, items: list[Item], it: Item, new: Item
    ) -> tuple[list[list[dict]] | None, list[list[dict]] | None]:
        """The partial-set bonus lists that are on for an edited worn set item of a character or its
        mercenary, before (`it` among `items`) and after (`new` in its place) the edit (_worn_set_lists);
        (None, None) for any other item, which describe then reads as nobody's."""
        if not (
            isinstance(obj, Character)
            and it.mode == MODE_EQUIPPED
            and it.quality == 5
            and it.set_bonus_stats
        ):
            return None, None
        if merc:
            try:
                st = self._merc_state(obj, self._merc_types())
            except Refused:
                st = None
            if st is None:
                return None, None
            kw: dict = {"merc_info": st["info"], "merc_level": st["level"]}
        else:
            kw = {"owner": obj}
        after = [new if o is it else o for o in items]
        return (
            self._worn_set_lists(items, **kw).get(id(it)),
            self._worn_set_lists(after, **kw).get(id(new)),
        )

    def _edit_result(
        self,
        it: Item,
        pl,
        new: Item,
        level: int | None,
        placed_removed: list[tuple[Item, str]] = (),
        class_id: int | None = None,
        set_lists: tuple = (None, None),
    ) -> dict:
        """`class_id`: the owning character's class for the level requirement (None for an item of the
        mercenary or the shared stash, the game's non-player case). `set_lists`: the partial-set bonus
        lists that are on for the item before and after the edit (_edit_set_lists)."""
        t = self.tables
        return {
            "before": it.describe(
                t, level, class_id=class_id, active_set_lists=set_lists[0]
            ),
            "after": new.describe(
                t, level, class_id=class_id, active_set_lists=set_lists[1]
            ),
            "changes": pl.changes,
            "rolls": pl.rolls,
            "options": pl.options,
            "notes": pl.notes,
            "removed": [c.describe(t)["name"] for c in pl.removed],
            "unstacked": dict(pl.unstacked),
            "unsocketed_to": [lbl for _, lbl in placed_removed],
        }

    def op_item_edit_preview(
        self, owner: str, key: str, changes: dict | None = None, merc: bool = False
    ) -> dict:
        """The item as it is and as `changes` would make it, its rolls (range, value, perfect, editable)
        and what else can be changed. Writes nothing; `changes` in the answer is what item_edit takes."""
        _, obj, items, _, _, it, pl, new, level, _, _, placed_removed = self._edit(
            owner, key, changes, merc, write=False
        )
        cls = (
            None
            if _bool(merc, "merc") or isinstance(obj, SharedStash)
            else obj.class_id
        )
        sets = self._edit_set_lists(obj, _bool(merc, "merc"), items, it, new)
        res = self._edit_result(it, pl, new, level, placed_removed, cls, sets)
        res["key"] = key
        return res

    def op_item_edit(
        self, owner: str, key: str, changes: dict, merc: bool = False
    ) -> dict:
        """Change an item in place: rolls, sockets and fillers, ethereal, identify, repair, recharge,
        quantity, personalize (pd2save/itemedit.py). One write, backup first."""
        p, obj, items, store, cid, it, pl, new, level, taken, stacks, placed_removed = (
            self._edit(owner, key, changes, merc, write=True)
        )
        if not pl.changes:
            raise Refused("nothing to change: the item already is like that")
        old_items = list(items)
        edited_idx = items.index(it)
        items[edited_idx] = new
        if not merc and isinstance(obj, Character):
            if it.mode == MODE_EQUIPPED or (
                it.mode == MODE_STORED
                and it.page == PAGE_INVENTORY
                and self.tables.is_type(it.code, "char")
            ):
                problem = sheetmod.worn_edit_problem(
                    obj, self.tables, old_items, items, edited_idx
                )
                if problem:
                    raise Refused(problem)
        elif merc and it.mode == MODE_EQUIPPED:
            try:
                st = self._merc_state(obj, self._merc_types())
            except Refused:
                st = None
            if st is not None:
                problem = mercmod.edit_problem(
                    self.tables,
                    st["info"]["act"],
                    st["level"],
                    st["stats"],
                    old_items,
                    items,
                    edited_idx,
                )
                if problem:
                    raise Refused(problem)
        for o in taken.values():
            store.remove(o)
        for (
            k,
            n,
        ) in (
            pl.unstacked.items()
        ):  # one off a stack per filler taken from it (itemedit.stack_of)
            o = stacks[k]
            left = (itemedit.decode(o, self.tables).quantity or 0) - n
            if left <= 0:
                store.remove(o)
            else:
                try:
                    store[store.index(o)] = itemedit.build(
                        self.tables,
                        o,
                        itemedit.plan(self.tables, o, {"quantity": left}),
                    )
                except itemedit.EditError as e:
                    raise Refused(
                        f"the stack could not be lowered to {left}: {e}"
                    ) from e
        for out, _ in placed_removed:
            store.append(out)
        if merc:
            obj.set_merc_items(items)
        res = self._commit(
            [(p, obj.to_bytes())],
            "item_edit",
            {"owner": owner, "key": key, "changes": pl.changes, "merc": bool(merc)},
        )
        cls = (
            None
            if _bool(merc, "merc") or isinstance(obj, SharedStash)
            else obj.class_id
        )
        sets = self._edit_set_lists(obj, _bool(merc, "merc"), old_items, it, new)
        res.update(self._edit_result(it, pl, new, level, placed_removed, cls, sets))
        res["key"] = item_keys(items)[items.index(new)]
        return res

    def op_item_remove(self, owner: str, key: str) -> dict:
        p, obj, items, _ = self._owner_for_write(owner)
        it = self._find(items, key)
        items.remove(it)
        belt_moved = (
            self._evict_belt_overflow(obj)
            if isinstance(obj, Character)
            and it.mode == MODE_EQUIPPED
            and it.location == EQUIP_SLOTS.index("belt")
            else []
        )
        cube_moved = (
            self._evict_cube_items(obj)
            if isinstance(obj, Character) and it.code.strip() == CUBE_CODE
            else []
        )
        res = self._commit(
            [(p, obj.to_bytes())], "item_remove", {"owner": owner, "key": key}
        )
        res["removed"] = it.describe(self.tables)["name"]
        if belt_moved:
            res["belt_moved"] = [
                {"item": o.describe(self.tables, rolls=False)["name"], "to": lbl}
                for o, lbl in belt_moved
            ]
        self._cube_moved(res, cube_moved)
        return res

    def _new_guid(self, it: Item) -> None:
        """A fresh 32-bit id for `it` and every full item socketed in it (a jewel); compact items (runes,
        gems), ears and bit-25 items carry none. Callers hand in copies: `raw` is written in place."""
        if not (it.flag(FLAG_COMPACT) or it.flag(FLAG_EAR) or it.flag(25)):
            set_bits(
                it.raw, 111, 32, random.getrandbits(32)
            )  # GUID follows the 111-bit compact part
        for c in it.children:
            self._new_guid(c)

    def op_item_move(
        self,
        owner: str,
        key: str,
        where: str,
        to_owner: str | None = None,
        x: int | None = None,
        y: int | None = None,
        copy: bool = False,
    ) -> dict:
        copy = _bool(copy, "copy")
        to_owner = to_owner or owner
        p, obj, items, cid = self._owner_for_write(owner)
        it = self._find(items, key)
        places = parse_places(where)
        same = to_owner.lower() == owner.lower()
        if not same:
            tp, tobj, titems, tcid = self._owner_for_write(to_owner)
            # two spellings of one file: one item list, written once
            same = tp == p or str(tp).lower() == str(p).lower()
        if same:
            tp, tobj, titems, tcid = p, obj, items, cid
        moved = it.copy(children=True) if copy else it.copy()
        if copy:
            self._new_guid(moved)
        # one Horadric Cube per character (into the cube itself, _place gives its own reason)
        if (
            moved.code.strip() == CUBE_CODE
            and stash_owner(to_owner) is None
            and (copy or not same)
            and any(c.page != PAGE_CUBE for c in places)
            and any(o.code.strip() == CUBE_CODE for o in titems)
        ):
            raise Refused(f"{tobj.name} already has a Horadric Cube")
        if same and not copy:
            titems.remove(it)
        c = self._place_first(
            titems, moved, places, tcid, x, y, stash_owner(to_owner) is not None
        )
        titems.append(moved)
        if not same and not copy:
            items.remove(it)
        belt_moved = (
            self._evict_belt_overflow(obj)
            if not copy
            and isinstance(obj, Character)
            and it.mode == MODE_EQUIPPED
            and it.location == EQUIP_SLOTS.index("belt")
            else []
        )
        cube_moved = (
            self._evict_cube_items(obj)
            if not copy
            and not same
            and isinstance(obj, Character)
            and it.code.strip() == CUBE_CODE
            else []
        )
        writes = [(tp, tobj.to_bytes())]
        if not same and not copy:
            writes.append((p, obj.to_bytes()))
        res = self._commit(
            writes,
            "item_copy" if copy else "item_move",
            {"owner": owner, "key": key, "to": to_owner, "where": where},
        )
        res["item"] = item_keys(titems)[titems.index(moved)]
        res["placed"] = {c.label: 1}
        if belt_moved:
            res["belt_moved"] = [
                {"item": o.describe(self.tables, rolls=False)["name"], "to": lbl}
                for o, lbl in belt_moved
            ]
        self._charm_notes(res, [moved])
        self._cube_moved(res, cube_moved)
        return res

    def op_item_copy(
        self,
        owner: str,
        key: str,
        where: str,
        to_owner: str | None = None,
        x: int | None = None,
        y: int | None = None,
    ) -> dict:
        return self.op_item_move(owner, key, where, to_owner, x, y, copy=True)

    # ------------------------------------------------------------ every item of one grid at once
    def _bulk_place(self, owner: str, where: str) -> Container:
        """The one place a whole-grid or belt change works on, of the right kind for its owner."""
        if not isinstance(where, str) or "," in where or not where.strip():
            raise Refused(
                "give one place: inventory, belt, stash, cube or shared:<1-9>"
            )
        c = parse_where(where)
        if c.mode not in (MODE_STORED, MODE_BELT):
            raise Refused(
                "give one place: inventory, belt, stash, cube or shared:<1-9>"
            )
        if c.in_stash_file != (stash_owner(owner) is not None):
            raise Refused(_WRONG_KIND)
        return c

    @staticmethod
    def _stored_in(items: list[Item], c: Container) -> list[Item]:
        if c.mode == MODE_BELT:
            return sorted(
                (it for it in items if it.mode == MODE_BELT), key=lambda it: it.x
            )
        return [
            it
            for it in items
            if it.mode == MODE_STORED
            and it.page == c.page
            and (not c.in_stash_file or it.location == c.location)
        ]

    def stored_items(self, owner: str, where: str) -> list[Item]:
        """The owner's items stored in exactly one place: inventory, belt, stash, cube or shared:<1-9>."""
        c = self._bulk_place(owner, where)
        return self._stored_in(self._owner(owner)[2], c)

    def bulk_keeps(self, it: Item) -> bool:
        """An item Delete all leaves where it is: the Horadric Cube, or a quest item (as equip_item tells one)."""
        d = self.tables.item(it.code)
        # the tables decide, not flag bit 0: it is also set on gear a hireling wore
        return it.code.strip() == CUBE_CODE or bool(d and d.quest)

    def _item_name(self, it: Item) -> str:
        return it.describe(self.tables, rolls=False).get("name") or it.code.strip()

    def op_items_move_all(
        self, owner: str, from_where: str, where: str, to_owner: str | None = None
    ) -> dict:
        """Every item stored in one place (`from_where`) moved to `where` (one place, or several separated by
        commas, each item going to the first with room), in one write and one backup. All or nothing: when one
        item finds no room, nothing moves. Larger items are placed first. The Horadric Cube is offered only the
        places that are not the cube; with none it stays and is named in `left`."""
        _want(
            owner=(owner, str),
            from_where=(from_where, str),
            where=(where, str),
            to_owner=(to_owner, (str, type(None))),
        )
        to_owner = to_owner or owner
        src = self._bulk_place(owner, from_where)
        p, obj, items, cid = self._owner_for_write(owner)
        places = parse_places(where)
        same = to_owner.lower() == owner.lower()
        if not same:
            tp, tobj, titems, tcid = self._owner_for_write(to_owner)
            # two spellings of one file: written once, or the second write would undo the first
            same = tp == p or str(tp).lower() == str(p).lower()
        if same:
            tp, tobj, titems, tcid = p, obj, items, cid
        if same and any(
            (c.mode, c.page, c.location, c.in_stash_file)
            == (src.mode, src.page, src.location, src.in_stash_file)
            for c in places
        ):
            raise Refused(f"the items are already in the {src.label}")
        batch = self._stored_in(items, src)
        if not batch:
            raise Refused(f"nothing to move: the {src.label} is empty")
        t = self.tables

        def area(it: Item) -> int:
            d = t.item(it.code)
            return d.width * d.height if d else 1

        batch.sort(key=lambda it: (-area(it), it.y, it.x))
        not_cube = [c for c in places if c.page != PAGE_CUBE]
        stash_to = stash_owner(to_owner) is not None
        # a character keeps one Horadric Cube: to another character who has one, it stays
        has_cube = (
            not same
            and not stash_to
            and any(o.code.strip() == CUBE_CODE for o in titems)
        )
        # the Horadric Cube, when the cube is the only place to go to, stays where it is
        stays = [
            (not not_cube or has_cube) and it.code.strip() == "box" for it in batch
        ]
        left = [it for it, s in zip(batch, stays) if s]
        go = [it for it, s in zip(batch, stays) if not s]
        if not go:
            if has_cube:
                raise Refused(
                    f"nothing to move: only the Horadric Cube is there, and {tobj.name} already has one"
                )
            raise Refused(
                "nothing to move: only the Horadric Cube is there, and it does not go inside the cube"
            )
        labels = ", ".join(c.label for c in places)
        moved: list[Item] = []
        placed: dict[str, int] = {}
        for it in go:
            # its own raw (placement writes to it; the original stays intact if nothing moves),
            # with every decoded field kept for the charm notes and later readers
            new = it.copy()
            del items[next(i for i, o in enumerate(items) if o is it)]
            try:
                c = self._place_first(
                    titems,
                    new,
                    not_cube if it.code.strip() == "box" else places,
                    tcid,
                    None,
                    None,
                    stash_to,
                )
            except Refused as e:
                if not str(e).startswith("no room"):
                    raise Refused(f"{e}; nothing was moved") from e
                raise Refused(
                    f"room for {len(moved)} of {len(go)} items in the {labels}; nothing was moved"
                ) from e
            titems.append(new)
            moved.append(new)
            placed[c.label] = placed.get(c.label, 0) + 1
        # what was inside a cube that went to another file comes out into the cells the move freed
        cube_moved = (
            self._evict_cube_items(obj)
            if not same
            and isinstance(obj, Character)
            and any(it.code.strip() == CUBE_CODE for it in go)
            else []
        )
        writes = [(tp, tobj.to_bytes())]
        if not same:
            writes.append((p, obj.to_bytes()))
        res = self._commit(
            writes,
            "items_move_all",
            {"owner": owner, "from": from_where, "to": to_owner, "where": where},
        )
        res.update(
            moved=len(moved), placed=placed, left=[self._item_name(it) for it in left]
        )
        self._charm_notes(res, moved)
        self._cube_moved(res, cube_moved)
        return res

    def op_items_remove_all(self, owner: str, where: str) -> dict:
        """Every item stored in one place deleted in one write and one backup, except the Horadric Cube and
        quest items (bulk_keeps), which stay and are named in `kept`."""
        _want(owner=(owner, str), where=(where, str))
        c = self._bulk_place(owner, where)
        p, obj, items, _ = self._owner_for_write(owner)
        there = self._stored_in(items, c)
        if not there:
            raise Refused(f"nothing to delete: the {c.label} is empty")
        kept = [it for it in there if self.bulk_keeps(it)]
        gone = [it for it in there if not self.bulk_keeps(it)]
        if not gone:
            raise Refused(
                "nothing to delete: only the Horadric Cube and quest items are there, "
                "and Delete all keeps them"
            )
        out = {id(it) for it in gone}
        items[:] = [it for it in items if id(it) not in out]
        res = self._commit(
            [(p, obj.to_bytes())], "items_remove_all", {"owner": owner, "where": where}
        )
        res.update(
            count=len(gone),
            removed=[self._item_name(it) for it in gone],
            kept=[self._item_name(it) for it in kept],
        )
        return res

    # ------------------------------------------------------------ mercenary
    def _merc_types(self) -> dict[int, dict]:
        types = mercmod.types(self.tables)
        if not types:
            raise Refused(
                "this build's Hireling.txt is not in the table cache; update the save tool on "
                "the save host (deploy/savehost/install.sh) so it extracts it"
            )
        return types

    def _merc_state(self, ch: Character, types: dict[int, dict]) -> dict | None:
        """The character's merc as numbers (None: it has none). Refused if its type is unknown."""
        hdr = mercmod.header(ch.prefix)
        if not hdr["seed"]:
            return None
        info = types.get(hdr["id"])
        if info is None:
            raise Refused(
                f"the mercenary's type id {hdr['id']} is not in this build's Hireling.txt"
            )
        level = mercmod.level_for_exp(
            info, hdr["experience"], mercmod.max_merc_level(self.tables)
        )
        return {
            **hdr,
            "info": info,
            "level": level,
            "stats": mercmod.base_stats(info, level),
            "dead": bool(hdr["flags"] & mercmod.MERC_DEAD),
        }

    def _merc_view(self, ch: Character) -> dict:
        t = self.tables
        out: dict = {
            "present": False,
            "expansion": ch.expansion,
            "max_level": min(ch.level, mercmod.max_merc_level(t)),
            "panel": mercmod.panel(t),
            "rules": mercmod.rules_summary(),
        }
        if not ch.expansion:
            out["note"] = "Mercenaries are saved only for expansion characters."
            return out
        types = mercmod.types(t)
        if not types:
            out["note"] = (
                "Hireling.txt is not in the save tool's table cache yet; update the save tool on "
                "the save host (deploy/savehost/install.sh)."
            )
            return out
        out["types"] = [
            {
                "id": i["id"],
                "act": i["act"],
                "hireling": i["hireling"],
                "variant": i["variant"],
                "difficulty": DIFFICULTIES[i["difficulty"] - 1]
                if 1 <= i["difficulty"] <= 3
                else "",
                "hire_level": i["hire_level"],
            }
            for i in sorted(types.values(), key=lambda i: i["id"])
        ]
        try:
            st = self._merc_state(ch, types)
        except Refused as e:
            out["note"] = str(e)
            return out
        if st is None:
            return out
        info, level = st["info"], st["level"]
        nm = mercmod.names(t, info)
        k = info["exp_per_lvl"]
        items = ch.merc_items.items if ch.merc_items else []
        out.update(
            {
                "present": True,
                "dead": st["dead"],
                "type": st["id"],
                "act": info["act"],
                "hireling": info["hireling"],
                "variant": info["variant"],
                "difficulty": DIFFICULTIES[info["difficulty"] - 1]
                if 1 <= info["difficulty"] <= 3
                else "",
                "level": level,
                "experience": st["experience"],
                "level_exp": mercmod.exp_for_level(k, level),
                "next_level_exp": mercmod.exp_for_level(k, level + 1)
                if level < mercmod.max_merc_level(t)
                else None,
                "name_index": st["name_index"],
                "names": nm,
                "name": (
                    nm[st["name_index"]]
                    if nm and st["name_index"] < len(nm)
                    else nm[0]
                    if nm
                    else f"name #{st['name_index']}"
                ),
                "stats": st["stats"],
                "skills": mercmod.skills(t, info, level),
                "items": self._items_view(items, level=level, merc_info=info),
            }
        )
        return out

    def _merc_gear_eviction(
        self, ch: Character, act: int, new_level: int, stats: dict, items: list[Item]
    ) -> tuple[list[Item], list[tuple[Item, str]]]:
        """Move any worn mercenary item that no longer fits `act`/`new_level` into the character's
        inventory or stash, largest first. Returns (kept_items, [(item, place_label), ...]); raises
        Refused before anything is written when any evicted item does not fit."""
        t = self.tables
        kept = list(items)
        evicted: list[Item] = []
        while True:
            # as the merc's sheet finds them (the game's refresh of the worn items): again after each
            # round, since a bow taken away leaves its quiver's stats off
            bad = mercmod.worn_problems(
                t,
                act,
                new_level,
                stats,
                kept,
                equipped_only=False,
                bowless_quiver=False,
            )
            if not bad:
                break
            for i in sorted(bad, reverse=True):
                evicted.append(kept.pop(i))
        if not evicted:
            return kept, []

        def area(o: Item) -> int:
            d = t.item(o.code)
            return d.width * d.height if d else 1

        evicted.sort(key=lambda o: (-area(o), o.location))
        places = [parse_where("inventory"), parse_where("stash")]
        moved: list[tuple[Item, str]] = []
        for o in evicted:
            try:
                c = self._place_first(
                    ch.items.items, o, places, ch.class_id, None, None, False
                )
            except Refused as e:
                raise Refused(
                    f"no room in the inventory or stash for {len(evicted)} mercenary "
                    f"item{'s' if len(evicted) != 1 else ''} that no longer fit "
                    f"({', '.join(self._item_name(x) for x in evicted)}): make room first"
                ) from e
            ch.items.items.append(o)
            moved.append((o, c.label))
        return kept, moved

    def op_set_mercenary(
        self,
        name: str,
        type: int | None = None,
        merc_name: str | None = None,
        level: int | None = None,
        revive: bool = False,
    ) -> dict:
        """Change the merc: type (Hireling.txt Id: act, variant and difficulty), name (one of the type's
        names), level (experience set to match), revive. A character without a merc gets one of
        `type` (hired). One write, one backup; on a type or level change, worn items that no longer fit
        are moved into the character's inventory or stash."""
        revive = _bool(revive, "revive")
        for v, label in ((type, "type"), (level, "level")):
            if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
                raise Refused(f"{label} must be a number")
        if merc_name is not None and (
            not isinstance(merc_name, str) or not 1 <= len(merc_name) <= 40
        ):
            raise Refused("merc_name must be one of the mercenary type's names")
        if type is None and merc_name is None and level is None and not revive:
            raise Refused("give a type, merc_name, level and/or revive=true")
        p, ch = self.load_char(name)
        if not ch.expansion or ch.merc_span is None:
            raise Refused(
                f"{ch.name} is not an expansion character, so it cannot have a mercenary"
            )
        t = self.tables
        types = self._merc_types()
        st = self._merc_state(ch, types)
        if st is None and type is None:
            raise Refused(f"{ch.name} has no mercenary; give a type to hire one")
        if type is not None and type not in types:
            raise Refused(
                f"mercenary type {type} is not in this build's Hireling.txt (expansion rows)"
            )
        info = types[type] if type is not None else st["info"]
        max_lvl = mercmod.max_merc_level(t)
        cap = min(ch.level, max_lvl)
        if level is not None:
            new_level = level
        elif st is not None:
            new_level = st["level"]
        else:  # a new hire: the type's hiring level, as low as the character allows
            new_level = min(info["hire_level"], cap)
        type_changed = st is not None and type is not None and type != st["id"]
        level_changed = st is not None and level is not None and level != st["level"]
        if st is None or level_changed:
            if not 1 <= new_level <= cap:
                raise Refused(
                    f"mercenary level must be 1-{cap} (not above {ch.name}'s level, "
                    f"and the game stops mercenaries at {max_lvl})"
                )
        elif not 1 <= new_level <= max_lvl:
            raise Refused(f"mercenary level must be 1-{max_lvl}")
        nm = mercmod.names(t, info) or []
        if merc_name is not None:
            hits = [
                i
                for i, n in enumerate(nm)
                if n.strip().lower() == merc_name.strip().lower()
            ]
            if not hits:
                raise Refused(
                    f"{merc_name!r} is not a name of this mercenary type"
                    + (f" (e.g. {', '.join(nm[:5])})" if nm else "")
                )
            name_index = hits[0]
        elif st is not None and st["name_index"] < max(len(nm), 1):
            name_index = st["name_index"]
        else:
            name_index = (
                0  # what the game itself does with a name past the type's last one
            )
        items = list(ch.merc_items.items) if ch.merc_items else []
        kept: list[Item] = items
        moved: list[tuple[Item, str]] = []
        if (type_changed or level_changed) and items:
            stats = mercmod.base_stats(info, new_level)
            kept, moved = self._merc_gear_eviction(
                ch, info["act"], new_level, stats, items
            )
        flags = st["flags"] if st is not None else 0
        if revive:
            flags &= ~mercmod.MERC_DEAD
        seed = st["seed"] if st is not None else random.randrange(1, 1 << 32)
        exp = mercmod.exp_for_level(info["exp_per_lvl"], new_level)
        if (
            st is not None
            and level in (None, st["level"])
            and mercmod.level_for_exp(info, st["experience"], max_lvl) == new_level
        ):
            exp = st["experience"]  # same level: keep the progress made inside it
        mercmod.write_header(
            ch.prefix,
            flags=flags,
            seed=seed,
            name_index=name_index,
            mid=info["id"],
            exp=exp,
        )
        if st is None:
            ch.set_merc_items([])
        elif moved:
            ch.set_merc_items(kept)
        res = self._save_char(
            p,
            ch,
            "set_mercenary",
            {
                "name": name,
                "type": type,
                "merc_name": merc_name,
                "level": level,
                "revive": revive,
            },
        )
        if moved:
            res["took_off"] = [
                {"item": self._item_name(o), "to": lbl} for o, lbl in moved
            ]
        res["mercenary"] = self._merc_view(ch)
        return res

    def _merc_for_items(self, ch: Character) -> dict:
        st = (
            self._merc_state(ch, self._merc_types())
            if ch.expansion and ch.merc_span is not None
            else None
        )
        if st is None:
            raise Refused(f"{ch.name} has no mercenary")
        if st["dead"]:
            raise Refused(
                "the mercenary is dead; revive it first (the game takes no items from a dead "
                "mercenary)"
            )
        return st

    def op_merc_equip(
        self,
        name: str,
        owner: str | None = None,
        key: str | None = None,
        forge: dict | None = None,
        code: str | None = None,
        quantity: int | None = None,
        sockets: int | None = None,
        ethereal: bool | None = None,
        copy: bool | None = None,
    ) -> dict:
        """Give the merc an item from the character's inventory, stash or cube (owner = the character)
        or from the shared stash (owner = 'shared'); or a copy of any character's or the shared
        stash's item (copy = true), an item made by the forge (forge = spec) or a new plain item
        (code). The slot follows from the item; an item already in that slot (and the other hand's
        item when the two cannot be held together) goes back to where the new one came from, or into
        the character's inventory for a copy, a forged or a new item."""
        spec = self._item_spec(
            owner, key, forge, code, quantity, sockets, ethereal, copy
        )
        if "owner" in spec and not spec.get("copy"):
            if not isinstance(owner, str) or not isinstance(key, str):
                raise Refused("owner and key must be text")
            if (
                stash_owner(owner) is None
                and owner.strip().lower() != name.strip().lower()
            ):
                raise Refused(
                    "the item must come from the same character or a shared stash "
                    "(or give copy = true)"
                )
        p, ch = self.load_char(name)
        st = self._merc_for_items(ch)
        t = self.tables
        it, src, _owner = self._whatif_item(name, spec)
        from_shared = src == "shared"
        if from_shared:  # the stash the item is in: the softcore or the hardcore one
            sp, stash, src_items, _ = self._owner_for_write(_owner)
        elif src == "self":
            src_items = ch.items.items
        else:  # forge, new, copy: nothing leaves a file
            src_items = None
        if src_items is not None:
            it = self._find(src_items, key)
            if it.mode != MODE_STORED:
                raise Refused(
                    "only items in an inventory, stash or cube can be given (unequip it first, "
                    "or give copy = true)"
                )
            source = self._container_of(it, from_shared)
        else:
            source = parse_where("inventory")
        worn = list(ch.merc_items.items)
        try:
            loc = mercmod.slot_for(t, st["info"]["act"], it)
            new_worn, off = sheetmod.place_on_merc(worn, it, loc, t)
            probs = mercmod.worn_problems(
                t,
                st["info"]["act"],
                st["level"],
                st["stats"],
                new_worn,
                equipped_only=False,
                bowless_quiver=False,
            )
            idx = len(new_worn) - 1
            if idx in probs:
                raise mercmod.MercError(probs[idx])
        except mercmod.MercError as e:
            raise Refused(f"{it.describe(t)['name']}: {e}") from e
        given = new_worn[-1]
        if src_items is not None:
            src_items.remove(it)
        back_items = src_items if src_items is not None else ch.items.items
        for o in off:
            self._place(back_items, o, source, ch.class_id, None, None, from_shared)
            back_items.append(o)
        ch.set_merc_items(new_worn)
        writes = [(p, ch.to_bytes())]
        if from_shared:
            writes.append((sp, stash.to_bytes()))
        res = self._commit(
            writes, "merc_equip", {"name": name, **self._spec_args(spec, src)}
        )
        res["slot"] = mercmod.SLOT_NAMES[loc]
        res["item"] = given.describe(t)["name"]
        if off:
            res["replaced"] = {"item": off[0].describe(t)["name"], "to": source.label}
            res["took_off"] = [
                {"item": o.describe(t)["name"], "to": source.label} for o in off
            ]
        res["mercenary"] = self._merc_view(ch)
        return res

    @staticmethod
    def _container_of(it: Item, in_stash_file: bool) -> Container:
        if in_stash_file:
            return Container(
                MODE_STORED, PAGE_STASH, it.location, True, f"shared tab {it.location}"
            )
        return {
            PAGE_INVENTORY: parse_where("inventory"),
            PAGE_STASH: parse_where("stash"),
            PAGE_CUBE: parse_where("cube"),
        }.get(it.page) or parse_where("inventory")

    def op_merc_unequip(
        self,
        name: str,
        slot: str,
        where: str = "inventory",
        x: int | None = None,
        y: int | None = None,
    ) -> dict:
        """Take an item off the merc (slot: head, torso, right hand, left hand, belt, feet, gloves)
        into the character's inventory, stash or cube, or a shared stash tab ('shared:<1-9>')."""
        locs = {v: k for k, v in mercmod.SLOT_NAMES.items()}
        if not isinstance(slot, str) or slot.strip().lower() not in locs:
            raise Refused(f"slot must be one of {', '.join(locs)}")
        loc = locs[slot.strip().lower()]
        c = parse_where(where)
        p, ch = self.load_char(name)
        self._merc_for_items(ch)
        worn = list(ch.merc_items.items)
        it = next(
            (o for o in worn if o.mode == MODE_EQUIPPED and o.location == loc), None
        )
        if it is None:
            raise Refused(f"the mercenary wears nothing in the {slot}")
        worn.remove(it)
        if c.in_stash_file:  # the shared stash the character opens: the hardcore one for hardcore (D664.1)
            sp, stash, titems, _ = self._owner_for_write(
                HC_SHARED if ch.hardcore else "shared"
            )
        else:
            titems = ch.items.items
        self._place(titems, it, c, ch.class_id, x, y, c.in_stash_file)
        titems.append(it)
        ch.set_merc_items(worn)
        writes = [(p, ch.to_bytes())]
        if c.in_stash_file:
            writes.append((sp, stash.to_bytes()))
        res = self._commit(
            writes, "merc_unequip", {"name": name, "slot": slot, "where": where}
        )
        res["item"] = it.describe(self.tables)["name"]
        res["to"] = c.label
        res["mercenary"] = self._merc_view(ch)
        return res

    # ------------------------------------------------------------ effective sheet (DECISIONS 47)
    @staticmethod
    def _sheet_options(
        weapon_set,
        auras,
        target=None,
        target_difficulty=None,
        target_mods=None,
        conviction=None,
        lower_resist=None,
        corpse=None,
        corpse_level=None,
    ) -> "sheetmod.Options":
        if corpse is not None and (
            not isinstance(corpse, str) or not 0 < len(corpse) <= 60
        ):
            raise Refused("corpse must be a monster id (MonStats.txt Id)")
        if (corpse is None) != (corpse_level is None):
            raise Refused("corpse and corpse_level go together")
        if corpse_level is not None and (
            isinstance(corpse_level, bool)
            or not isinstance(corpse_level, int)
            or not 1 <= corpse_level <= 120
        ):
            raise Refused("corpse_level must be a monster level from 1 to 120")
        if target is not None and (
            not isinstance(target, str) or not 0 < len(target) <= 60
        ):
            raise Refused("target must be a monster id (MonStats.txt Id)")
        if target_mods is not None and (
            not isinstance(target_mods, list)
            or len(target_mods) > 3
            or not all(isinstance(m, str) and 0 < len(m) <= 30 for m in target_mods)
        ):
            raise Refused(
                "target_mods must be a list of at most 3 monster modifier names"
            )
        for k, v in (("conviction", conviction), ("lower_resist", lower_resist)):
            if v is not None and (
                isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 99
            ):
                raise Refused(f"{k} must be a skill level from 0 to 99")
        if not target and (target_mods or conviction or lower_resist):
            raise Refused(
                "target_mods, conviction and lower_resist need a target monster"
            )
        if target_difficulty is not None and target_difficulty not in (
            "normal",
            "nightmare",
            "hell",
        ):
            raise Refused("target_difficulty must be normal, nightmare or hell")
        if weapon_set is not None and (
            isinstance(weapon_set, bool) or weapon_set not in (1, 2)
        ):
            raise Refused("weapon_set must be 1 or 2")
        if auras is not None and (
            not isinstance(auras, list)
            or len(auras) > 8
            or not all(isinstance(a, str) and len(a) <= 60 for a in auras)
        ):
            raise Refused("auras must be a list of at most 8 skill names")
        return sheetmod.Options(
            weapon_set=weapon_set,
            auras=list(auras or []),
            target=target or None,
            target_difficulty=target_difficulty,
            target_mods=list(target_mods or []),
            curses={
                k: v
                for k, v in (("conviction", conviction), ("lower_resist", lower_resist))
                if v
            },
            corpse=corpse or None,
            corpse_level=corpse_level,
        )

    def _merc_party(self, ch: Character) -> tuple[list, str | None]:
        """The mercenary's auras that run on the character (DECISIONS 66), taken from its merc_sheet
        as it is (its own and item auras; no buffs), and a note when there are none to count."""
        if not ch.expansion or ch.merc_span is None:
            return [], None
        try:
            st = self._merc_state(ch, self._merc_types())
            if st is None:
                return [], None
            if st["dead"]:
                return (
                    [],
                    "The mercenary is dead: its auras do not count until it is revived.",
                )
            res = self._merc_sheet(
                ch, st, list(ch.merc_items.items) if ch.merc_items else [], None
            )
        except (Refused, mercmod.MercError) as e:
            return [], f"The mercenary's auras are not counted: {e}"
        return sheetmod.merc_party(res), None

    def _sheet_with_party(
        self, ch: Character, party: tuple[list, str | None], **kw
    ) -> dict:
        res = sheetmod.compute(ch, self.tables, party=party[0], **kw)
        if party[1]:
            res["notes"].insert(0, party[1])
        return res

    def _with_stash_gold(self, ch: Character, res: dict) -> dict:
        """A local save's sheet with Stats (8)'s Stash Gold as PD2 loads it: its shared stash's gold
        (pd2_hc_shared.stash's for a hardcore one, 0 with no such file), not the .d2s goldbank PD2 ignores
        (D598.1); 0 without sources when that stash cannot be read. Only op_sheet calls this: an online
        (armory) character or a what-if sheet never reads this Save folder's shared stash."""
        if "advanced" not in res:
            return res
        try:
            gold, note = self._stash_gold_view(ch.hardcore)
        except OSError as e:
            gold, note = None, str(e)
        bank = {"value": 0, "label": "Stash gold", "sources": []}
        if gold is not None:
            where = f"{'hardcore ' if ch.hardcore else ''}shared stash ({self._stash_path(ch.hardcore).name})"
            bank["value"] = gold
            if not note:
                bank["sources"] = [{"from": where, "kind": "stash", "value": gold}]
        res["advanced"]["goldbank"] = bank
        return res

    def op_sheet(
        self,
        name: str,
        weapon_set: int | None = None,
        auras: list | None = None,
        target: str | None = None,
        target_difficulty: str | None = None,
        target_mods: list | None = None,
        conviction: int | None = None,
        lower_resist: int | None = None,
        corpse: str | None = None,
        corpse_level: int | None = None,
    ) -> dict:
        """The character's effective stats as the game computes them, each with its sources; the
        mercenary's auras count as running on it (DECISIONS 66); damage per hit against `target`
        (a MonStats Id) when given, else 0% resistance (D267.1), with its champion/unique
        modifiers and Conviction / Lower Resist levels (D285.1); `corpse` + `corpse_level`: the
        corpse Corpse Explosion blows up, at target_difficulty (D637.1)."""
        _p, ch = self.load_char(name)
        opts = self._sheet_options(
            weapon_set,
            auras,
            target,
            target_difficulty,
            target_mods,
            conviction,
            lower_resist,
            corpse,
            corpse_level,
        )
        try:
            return self._with_stash_gold(
                ch, self._sheet_with_party(ch, self._merc_party(ch), options=opts)
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e

    @staticmethod
    def _item_spec(
        owner=None,
        key=None,
        forge=None,
        code=None,
        quantity=None,
        sockets=None,
        ethereal=None,
        copy=None,
    ) -> dict:
        """The item to put on, from flat equip arguments (equip_item, merc_equip), as _whatif_item
        takes it. Exactly one source: owner + key (copy: a copy of it), forge, or code."""
        given = [
            n
            for n, v in (
                ("owner + key", owner if owner is not None else key),
                ("forge", forge),
                ("code", code),
            )
            if v is not None
        ]
        if len(given) != 1:
            raise Refused(
                "give one item: owner + key, forge (a spec) or code (a plain item)"
            )
        if code is not None:
            spec = {"code": code}
            spec.update(
                {
                    k: v
                    for k, v in (
                        ("quantity", quantity),
                        ("sockets", sockets),
                        ("ethereal", ethereal),
                    )
                    if v is not None
                }
            )
            return spec
        if forge is not None:
            return {"forge": forge}
        spec = {"owner": owner, "key": key}
        if copy is not None:
            spec["copy"] = copy
        return spec

    @staticmethod
    def _spec_args(spec: dict, src: str) -> dict:
        """The flat equip arguments that name the same item again (for the log and `propose`)."""
        if src == "forge":
            return {"forge": spec["forge"]}
        if src == "new":
            return {
                k: spec[k]
                for k in ("code", "quantity", "sockets", "ethereal")
                if k in spec
            }
        out = {"owner": spec["owner"], "key": spec["key"]}
        if src == "copy":
            out["copy"] = True
        return out

    def _best_base(
        self, ch: Character, item: dict, sheet: dict
    ) -> tuple[dict, dict | None]:
        """A runeword forge spec whose base is "best" (Forge #935, D935.1: "Try it on" from a reference page) gets
        the best base this character can use (gamedata.runewords.best_base, against its sheet's strength and
        dexterity), so the what-if, its `propose` and a later equip name a real base. Anything else is returned
        as it is, with None."""
        spec = item.get("forge") if isinstance(item, dict) else None
        if not isinstance(spec, dict) or spec.get("base") != BEST_BASE:
            return item, None
        if spec.get("quality") != "runeword":
            raise Refused(f'base "{BEST_BASE}" is for a runeword only')
        a = sheet["attributes"]
        try:
            choice = gd_runewords.best_base(
                self.tables,
                spec.get("id"),
                CLASS_CODES[ch.class_id],
                ch.level,
                a["strength"]["value"],
                a["dexterity"]["value"],
            )
        except ValueError as e:
            raise Refused(str(e)) from e
        return {**item, "forge": {**spec, "base": choice["code"]}}, choice

    def _whatif_item(self, name: str, item: dict) -> tuple[Item, str, str | None]:
        """(item, where it comes from: 'self' | 'shared' | 'other' | 'forge' | 'new' | 'copy', owner)
        for a what-if or an equip: {"owner": character, "shared" or "hc shared", "key": item key, "copy": bool},
        {"forge": spec} or {"code": plain item code, "quantity", "sockets", "ethereal"} (item_add's
        plain items). A copy (DECISIONS 60) gets a new GUID, as item_copy gives it; the original
        stays where it is, worn or not."""
        if not isinstance(item, dict):
            raise Refused(
                "item must be {owner, key}, {forge: spec} or {code: plain item code}"
            )
        if "forge" in item:
            if (
                isinstance(item["forge"], dict)
                and item["forge"].get("base") == BEST_BASE
            ):
                raise Refused(
                    f'base "{BEST_BASE}" is for a runeword tried on a character (whatif) only'
                )
            it, _p, _d = self._forge(item["forge"])
            return it, "forge", None
        if "code" in item:
            code = item["code"]
            _want(code=(code, str))
            if self.tables.item(code) is None:
                raise Refused(f"unknown item code {code!r} (use item_codes to search)")
            q, so, eth = (
                item.get("quantity"),
                item.get("sockets", 0),
                item.get("ethereal", False),
            )
            _want(sockets=(so, int))
            if q is not None:
                _want(quantity=(q, int))
            try:
                it = build_item(
                    self.tables,
                    code,
                    quantity=q,
                    sockets=so,
                    ethereal=_bool(eth, "ethereal"),
                    guid=random.getrandbits(32),
                )
            except ValueError as e:
                raise Refused(str(e)) from e
            return it, "new", None
        owner, key = item.get("owner"), item.get("key")
        if (
            not isinstance(owner, str)
            or not isinstance(key, str)
            or not owner
            or not key
        ):
            raise Refused(
                "item needs owner (a character, 'shared' or 'hc shared') and key"
            )
        copy = _bool(item.get("copy", False), "copy")
        hc = stash_owner(owner)
        if hc is not None:  # the softcore or the hardcore shared stash (D664.1)
            owner = HC_SHARED if hc else "shared"
            _p, st = self.load_stash(hc)
            found, src = self._find(st.items.items, key), "shared"
        elif owner.strip().lower() == name.strip().lower():
            _p, ch = self.load_char(name)
            found, src = self._find(ch.items.items, key), "self"
        else:
            _p, other = self.load_char(owner)
            found, src = self._find(other.items.items, key), "other"
        if not copy:
            return found, src, owner
        dup = sheetmod._clone(found)  # its own bytes: this load is never written back
        dup.children = [sheetmod._clone(c) for c in found.children]
        self._new_guid(dup)
        return dup, "copy", owner

    def op_whatif(
        self,
        name: str,
        item: dict,
        slot: str | None = None,
        weapon_set: int | None = None,
        auras: list | None = None,
        target: str | None = None,
        target_difficulty: str | None = None,
        target_mods: list | None = None,
        conviction: int | None = None,
        lower_resist: int | None = None,
    ) -> dict:
        """The sheet before and after wearing an item (from this character, another one, the
        shared stash or the item forge) in a slot, and what changes. Nothing is written."""
        opts = self._sheet_options(
            weapon_set,
            auras,
            target,
            target_difficulty,
            target_mods,
            conviction,
            lower_resist,
        )
        _p, ch = self.load_char(name)
        t = self.tables
        if slot is not None and not isinstance(slot, str):
            raise Refused("slot must be text")
        party = self._merc_party(ch)
        try:
            before = self._sheet_with_party(ch, party, options=opts)
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        item, base_choice = self._best_base(ch, item, before)
        it, src, owner = self._whatif_item(name, item)
        try:
            ws = before["weapon_set"]
            new_items, used, notes = sheetmod.place_for_whatif(
                t, ch, ch.items.items, it, slot, ws
            )
            watch = new_items[-1]
            after = self._sheet_with_party(
                ch, party, items=new_items, options=opts, watch=watch
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        if not after["watched"]["counted"]:
            notes.append(
                f"{it.describe(t)['name']} would give nothing: {after['watched']['reason']}"
            )
        res = {
            "name": ch.name,
            "item": it.describe(t, ch.level, class_id=ch.class_id),
            "from": src,
            "slot": used,
            "weapon_set": ws,
            "changes": sheetmod.diff(before, after),
            "notes": notes,
            "counted": after["watched"]["counted"],
            "before": before,
            "after": after,
        }
        if base_choice:
            res["base_choice"] = base_choice
        if not after["watched"]["counted"]:
            res["propose"] = None
        elif src in ("forge", "new", "copy"):
            res["propose"] = {
                "op": "equip_item",
                "args": {"name": ch.name, **self._spec_args(item, src), "slot": used},
            }
        elif it.mode != MODE_STORED:
            res["propose"] = None
            res["notes"].append(
                f"it is worn ({it.where()}) by {owner}: take it off first (item_move)"
            )
        else:
            res["propose"] = {
                "op": "equip_item",
                "args": {
                    "name": ch.name,
                    "owner": owner,
                    "key": item["key"],
                    "slot": used,
                },
            }
        return res

    # ------------------------------------------------------------ damage simulator (D244.1)
    def op_simulate(
        self, builds: list, target: dict | None = None, skills: list | None = None
    ) -> dict:
        """Which build does more damage on paper: up to 4 builds side by side, each skill's damage
        per hit, hits per second and DPS (against `target` when given: {monster, difficulty,
        players, curses: [{skill, level}]}), ranked by their best skill, with every assumption.
        A build: {"character": name} or {"armory": the armory JSON, "label"}; optional "whatif":
        [{"item": {owner, key} | {forge: spec}, "slot"}] tried on first, "auras" (its own),
        "party": [{skill, level, from}] (merc or party auras), "weapon_set", "skills" (names, else
        every damage skill), "levels" ({skill: level}). Nothing is written."""
        from . import simulate as sim

        t = self.tables
        if not isinstance(builds, list) or not 1 <= len(builds) <= sim.MAX_BUILDS:
            raise Refused(f"builds must be a list of 1-{sim.MAX_BUILDS} builds")
        if skills is not None and (
            not isinstance(skills, list) or len(skills) > sim.MAX_SKILLS
        ):
            raise Refused("skills must be a list of skill names")
        try:
            tgt = sim.resolve_target(t, target)
            results = []
            for i, b in enumerate(builds):
                if not isinstance(b, dict):
                    raise Refused("each build is an object")
                results.append(self._simulate_build(sim, b, i, tgt, skills))
        except sim.SimError as e:
            raise Refused(str(e)) from e
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        out = {
            "target": tgt and {k: v for k, v in tgt.items() if k != "reduce"},
            "builds": results,
            "ranking": sim.compare(results, tgt),
            "assumptions": sim.assumptions(tgt),
            # the entries behind the last assumption line, one by one: a view short of room leaves out
            # whole entries instead of cutting the line (the Discord compare, D408.1)
            "not_modelled": list(sim.NOT_MODELLED),
        }
        return sim.round_floats(out)

    def _simulate_build(self, sim, b: dict, i: int, tgt: dict | None, skills) -> dict:
        t = self.tables
        if "armory" in b:
            ch, _report, _chosen = self._armory_build(b["armory"], None, "normal")
            label, owner = b.get("label") or f"{ch.name} (armory)", None
        elif isinstance(b.get("character"), str):
            _p, ch = self.load_char(b["character"])
            label, owner = b.get("label") or ch.name, ch.name
        else:
            raise Refused(
                "a build needs character (a save name) or armory (the armory JSON)"
            )
        if not isinstance(label, str):
            raise Refused("label must be text")
        opts = self._sheet_options(b.get("weapon_set"), b.get("auras"))
        opts.party = list(b.get("party") or [])
        items, notes = None, []
        whatif = b.get("whatif") or []
        if not isinstance(whatif, list) or len(whatif) > 6:
            raise Refused("whatif must be a list of at most 6 {item, slot}")
        if whatif:
            ws = opts.weapon_set or (2 if sheetmod._active_set(ch) == 1 else 1)
            items = list(ch.items.items)
            for w in whatif:
                if not isinstance(w, dict):
                    raise Refused("a whatif entry is {item, slot}")
                it, _src, _own = self._whatif_item(owner or "", w.get("item"))
                if w.get("slot") is not None and not isinstance(w.get("slot"), str):
                    raise Refused("slot must be text")
                items, used, more = sheetmod.place_for_whatif(
                    t, ch, items, it, w.get("slot"), ws
                )
                notes += more
                label += f" + {it.describe(t)['name']} ({used})"
        merc, why = self._merc_party(
            ch
        )  # the living mercenary's auras count, as on the sheet (66)
        if why:
            notes.append(why)
        res = sim.simulate_one(
            t,
            ch,
            items,
            opts,
            label[:120],
            tgt,
            b.get("skills") or skills,
            b.get("levels"),
            merc,
        )
        if notes:
            res["notes"] = (res.get("notes") or []) + notes
        return res

        # ------------------------------------------------------------ mercenary sheet (DECISIONS 54)

    def _merc_sheet_state(self, ch: Character) -> dict:
        if not ch.expansion or ch.merc_span is None:
            raise Refused(
                f"{ch.name} is not an expansion character, so it has no mercenary"
            )
        st = self._merc_state(ch, self._merc_types())
        if st is None:
            raise Refused(f"{ch.name} has no mercenary")
        return st

    def _char_reach(self, ch: Character, character_auras: list | None) -> list:
        """The character's auras that reach its mercenary (D636.1): its sheet's to_mercenary with
        `character_auras` running (its item auras always run)."""
        try:
            return self._sheet_with_party(
                ch,
                self._merc_party(ch),
                options=self._sheet_options(None, character_auras),
            )["to_mercenary"]
        except sheetmod.SheetError as e:
            raise Refused(f"character_auras: {e}") from e

    def _merc_sheet(
        self,
        ch: Character,
        st: dict,
        items: list[Item],
        auras: list | None,
        watch: Item | None = None,
        reach: list | None = None,
        lean: bool = False,
    ) -> dict:
        t = self.tables
        info = st["info"]
        opts = self._sheet_options(None, auras)
        opts.lean = lean  # only what the planner reads (D894.1)
        opts.player_class = (
            ch.class_id
        )  # BH's mercenary Base AR takes the player's ToHitFactor (D1069.2)
        try:
            res = sheetmod.compute_merc(
                t, info, st["level"], items, options=opts, watch=watch, party=reach
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        nm = mercmod.names(t, info)
        head = {
            "name": (
                nm[st["name_index"]]
                if nm and st["name_index"] < len(nm)
                else nm[0]
                if nm
                else f"name #{st['name_index']}"
            ),
            "owner": ch.name,
            "type": st["id"],
            "hireling": info["hireling"],
            "variant": info["variant"],
            "difficulty": DIFFICULTIES[info["difficulty"] - 1]
            if 1 <= info["difficulty"] <= 3
            else "",
            "dead": st["dead"],
        }
        if st["dead"]:
            res["notes"].insert(
                0, "The mercenary is dead: these are its numbers once revived."
            )
        return {**head, **res}

    # ------------------------------------------------------------ min-max (D288.4-D288.6)
    def _minmax_char(self, name: str | None, armory: dict | None) -> Character:
        """The character a min-max plan is for: a save by `name`, or an online character converted in
        memory from its `armory` JSON as the import and the damage comparison do (D386.1). The second
        is never written and no save file is opened for it."""
        if (name is None) == (armory is None):
            raise Refused(
                "give name (a save character) or armory (an online character's armory JSON), not both"
            )
        if armory is not None:
            return self._armory_build(armory, None, "normal")[0]
        _want(name=(name, str))
        return self.load_char(name)[1]

    def _minmax_ctx(
        self,
        name: str | None,
        skill: str | None,
        weapon_set: int | None,
        auras: list | None,
        merc: bool = True,
        armory: dict | None = None,
    ):
        if skill is not None and not isinstance(skill, str):
            raise Refused("skill must be text")
        ch = self._minmax_char(name, armory)
        opts = self._sheet_options(weapon_set, auras)
        party = self._merc_party(ch)
        focus: list = [
            None
        ]  # the main skill once chosen: the plan's sheets work out its damage alone (D890.1)

        def compute(items, merc_party=None, full=False):
            # not full: only what the planner reads of the sheet (minmax.summary, Options.lean, D894.1)
            keep: dict = {}  # what the damage simulator (#244) needs, so DPS needs no second sheet
            o = sheetmod.Options(
                weapon_set=opts.weapon_set,
                auras=list(opts.auras),
                party=list(opts.party),
                keep=keep,
                focus=None if full else focus[0],
                lean=not full,
            )
            out = self._sheet_with_party(
                ch,
                party if merc_party is None else (merc_party, party[1]),
                items=items,
                options=o,
            )
            out["_keep"] = keep
            return out

        try:
            now = compute(
                list(ch.items.items), full=True
            )  # the main skill is chosen on every skill's numbers
            main = minmax.main_skill(now, skill)
        except (sheetmod.SheetError, minmax.MinMaxError) as e:
            raise Refused(str(e)) from e
        focus[0] = minmax.focus_for(self.tables, main["skill"])
        ctx = minmax.Ctx(
            self.tables,
            ch,
            compute,
            main,
            list(ch.items.items),
            ch.level,
            merc=self._minmax_merc(ch, party) if _bool(merc, "merc") else None,
            owned=self._owned_jewels(ch),
        )
        return ctx, now["weapon_set"]

    def _owned_jewels(self, ch: Character) -> dict:
        """The jewels lying in the character's inventory or personal stash, by item key: min-max may move
        them into a socket (D327.1). Not the cube's, nor the shared stash's (another file: one write)."""
        items = ch.items.items
        return {
            k: o
            for o, k in zip(items, item_keys(items))
            if o.mode == MODE_STORED
            and o.page in (PAGE_INVENTORY, PAGE_STASH)
            and not o.children
            and (o.compact or o.flag(FLAG_IDENTIFIED))
            and self.tables.is_type(o.code, "jewl")
        }

    def _minmax_merc(self, ch: Character, party: tuple) -> minmax.Merc | None:
        """The mercenary's side of a min-max plan (D307.2): its items, its sheet as merc_sheet works it out
        and the auras that reach the character (none while it is dead, as on the sheet)."""
        if (
            not ch.expansion
            or ch.merc_span is None
            or not ch.merc_items
            or not ch.merc_items.items
        ):
            return None
        try:
            st = self._merc_state(ch, self._merc_types())
        except (Refused, mercmod.MercError):
            return None
        if st is None:
            return None
        dead = st["dead"] or bool(party[1])

        def merc_party(ms: dict) -> list:
            return [] if dead else sheetmod.merc_party(ms)

        return minmax.Merc(
            lambda items, full=False: self._merc_sheet(
                ch, st, items, None, lean=not full
            ),
            merc_party,
            list(ch.merc_items.items),
            st["level"],
            check=lambda before_items, after_items, idx: mercmod.edit_problem(
                self.tables,
                st["info"]["act"],
                st["level"],
                st["stats"],
                before_items,
                after_items,
                idx,
            ),
        )

    @staticmethod
    def _minmax_kinds(kinds, allowed: tuple) -> tuple:
        if kinds is None:
            return allowed
        if not isinstance(kinds, list) or not all(
            isinstance(k, str) and k in allowed for k in kinds
        ):
            raise Refused(f"kinds must be a list of: {', '.join(allowed)}")
        return tuple(kinds)

    def _keyed(self, ctx, res_items: list[dict]) -> None:
        keys = item_keys(ctx.items)
        mkeys = item_keys(ctx.merc.items) if ctx.merc is not None else []
        for e in res_items:
            e["key"] = (mkeys if e.get("merc") else keys)[e.pop("index")]

    def op_minmax_options(
        self,
        name: str | None = None,
        skill: str | None = None,
        kinds: list | None = None,
        weapon_set: int | None = None,
        auras: list | None = None,
        merc: bool = True,
        armory: dict | None = None,
    ) -> dict:
        """For each worn item and charm, and each item the mercenary wears (`merc`: true), what it could
        still become (perfect rolls, each corruption and desecration outcome, the best socket filler: gem,
        rune or jewel, an upgraded base) and what each does to the build: the main skill's breakpoint,
        Hell resistances, its level and damage; for the mercenary's, its own numbers after those. Writes
        nothing. merc=false leaves the mercenary out. `armory` (the armory JSON) instead of `name`: an
        online character (D386.1)."""
        ctx, ws = self._minmax_ctx(name, skill, weapon_set, auras, merc, armory)
        try:
            res = minmax.options(ctx, ws, self._minmax_kinds(kinds, minmax.KINDS))
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        self._keyed(ctx, res["items"])
        res["name"] = ctx.ch.name
        res["notes"] = [
            "Each option is measured alone against the sheet as it is now; the plan "
            "(minmax_plan) measures each on top of the ones it already chose.",
            "Corruption chances are the cube's (CubeMain.txt). "
            + forger.DESECRATION_ODDS,
            "Mercenary items (merc: true) rank first by what their auras do for the character, then "
            "by the mercenary's attack frames, Hell resistances, damage per hit, hit recovery, life.",
            "Socket fillers are gems, runes or jewels made new (a jewel: a forge spec, perfect rolls), "
            'or the character\'s own jewels from its inventory or stash ({"key": ...}), which move; '
            "a socketed gem, rune or jewel that ranks lower is swapped, and what comes out goes to "
            "the stash. Each option is alone: two may name the same owned jewel.",
        ]
        if armory is not None:
            res["online"] = True
            res["notes"].append(ONLINE_PLAN_NOTE)
        return res

    def op_minmax_plan(
        self,
        name: str | None = None,
        skill: str | None = None,
        kinds: list | None = None,
        skip: list | None = None,
        weapon_set: int | None = None,
        auras: list | None = None,
        merc: bool = True,
        armory: dict | None = None,
        lower_max: list | None = None,
        target: dict | None = None,
        goal: str | None = None,
    ) -> dict:
        """One read-only plan that min-maxes the character's worn items, its charms and its mercenary's
        items for its build: an upgraded base (the cube's upgrade recipes, D308.3), perfect rolls, the best
        corruption and desecration outcome, the best fillers (gems, runes or jewels), each item edited in
        place with its rolls kept (owned jewels move into sockets, worse socketed fillers are swapped out
        to the stash, D327.1-D327.3), with the sheets before and after and the choices that were a trade-off.
        minmax_apply with the plan's steps makes it. merc=false leaves the mercenary out.
        `armory` (the armory JSON) instead of `name`: the same plan for an online character, converted
        in memory; it has no `apply`, because nothing here can change an online character (D386.1).
        A change that lowers a maximum resistance, or a resistance at its cap, is left out and listed
        under trade_offs (`lowers_max`); `lower_max` (item keys) takes it on those items (D456.1).
        `target` ({monster, difficulty, also: [other monsters of the same fight]}, the names compare_builds
        and monster_info take): only the Hell resistances of the elements the fight deals count, a higher
        maximum of one of them next, and only their maximums are kept (D458.1); `target` in the result
        says which. `goal` "mapping" (no target): each resistance counts only up to the base maximum (D861.1).
        """
        fight = self._fight(target)
        if goal is not None and (goal != minmax.MAPPING or target is not None):
            raise Refused('goal must be "mapping" (a fight is a target)')
        ctx, ws = self._minmax_ctx(name, skill, weapon_set, auras, merc, armory)
        minmax.set_goal(
            ctx, fight if fight is not None else goal
        )  # the goal rule (D848.1, D861.1)
        keys = item_keys(ctx.items)
        mkeys = item_keys(ctx.merc.items) if ctx.merc is not None else []
        if skip is not None and (
            not isinstance(skip, list) or not all(isinstance(k, str) for k in skip)
        ):
            raise Refused("skip must be a list of item keys")
        skip_i = {keys.index(k) for k in skip or [] if k in keys}
        skip_m = {mkeys.index(k) for k in skip or [] if k in mkeys}
        if lower_max is not None and (
            not isinstance(lower_max, list)
            or not all(isinstance(k, str) for k in lower_max)
        ):
            raise Refused("lower_max must be a list of item keys")
        low_i = {keys.index(k) for k in lower_max or [] if k in keys}
        low_m = {mkeys.index(k) for k in lower_max or [] if k in mkeys}
        try:
            res = minmax.plan(
                ctx,
                ws,
                self._minmax_kinds(kinds, minmax.PLAN_KINDS),
                skip_i,
                skip_m,
                low_i,
                low_m,
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        self._keyed(ctx, res["steps"])
        self._keyed(
            ctx, [t for t in res["trade_offs"] if "index" in t]
        )  # lower_max takes these keys
        before = self._sheet_with_party(
            ctx.ch,
            self._merc_party(ctx.ch),
            options=self._sheet_options(weapon_set, auras),
        )
        after = ctx.compute(
            ctx.item_list(), ctx.party, full=True
        )  # every skill: it is diffed with `before`
        after.pop("_keep", None)
        res.update(
            name=ctx.ch.name,
            changes=sheetmod.diff(before, after),
            apply={
                "op": "minmax_apply",
                "args": {
                    "name": ctx.ch.name,
                    "steps": [
                        {
                            "key": st["key"],
                            "changes": st["changes"],
                            **({"merc": True} if st.get("merc") else {}),
                        }
                        for st in res["steps"]
                    ],
                },
            },
            notes=[
                "Greedy: the character's items and charms in slot order, then the mercenary's; upgraded "
                "bases first (the cube's upgrade recipes, in place, rolls kept), then perfect rolls, "
                "corruptions, desecration, fillers, each measured on top of the earlier choices.",
                "Corruption chances are the cube's. " + forger.DESECRATION_ODDS,
                "Fillers are gems, runes or jewels made new (a jewel: a forge spec, perfect rolls), or "
                'the character\'s own jewels from its inventory or stash ({"key": ...}), which move '
                "into the socket; one that ranks the same as a made-new one is taken instead.",
                "A socketed gem, rune or jewel that ranks lower is swapped; what comes out goes to the "
                "stash (the inventory or cube when it is full), never away.",
                "An upgrade's runes and gem are not taken from the character.",
            ],
        )
        if ctx.merc is not None:
            res["merc_changes"] = sheetmod.diff(
                ctx.merc.compute(ctx.merc.items, full=True),
                ctx.merc.compute(ctx.merc.item_list(), full=True),
            )
            res["notes"].append(
                "Mercenary steps (merc: true) are ranked first by what their auras do for the "
                "character, then by its attack frames, Hell resistances, damage per hit, hit "
                "recovery and life (merc_before / merc_after)."
            )
        if fight is not None:
            res["target"] = fight
            res["notes"].append(fight["note"])
        elif goal == minmax.MAPPING:
            res["goal"] = minmax.MAPPING
            res["notes"].append(MAPPING_NOTE)
        if armory is not None:
            del res["apply"]
            res["online"] = True
            res["notes"].append(ONLINE_PLAN_NOTE)
        return res

    def _fight(self, target: dict | None) -> dict | None:
        """minmax.fight_needs for a plan's or a review's target, with the line that says what it does."""
        if target is None:
            return None
        if isinstance(
            target, dict
        ):  # an endgame fight's other bosses count too (D468.4)
            target = dict(
                target, also=gd_fights.fight_mates(self.tables, target, minmax.MAX_ALSO)
            )
        try:
            f = minmax.fight_needs(self.tables, target)
        except minmax.MinMaxError as e:
            raise Refused(str(e)) from e
        left = [r for r in minmax.RESISTS if r not in f["resistances"]]
        f["note"] = (
            f"Judged for {', '.join(f['monsters'])} ({f['difficulty']}), which deal"
            f"{'s' if len(f['monsters']) == 1 else ''} "
            f"{', '.join(f['deals']) or 'nothing the tables show'} (monster_info damage): only "
            f"{', '.join(f['resistances']) or 'no'} resistance counts"
            + (
                f"; {', '.join(left)} resistance is left out, neither a weak spot nor worth a change"
                if left
                else ""
            )
            + "."
        )
        return f

    def op_review(
        self,
        name: str | None = None,
        armory: dict | None = None,
        skill: str | None = None,
        target: dict | None = None,
        weapon_set: int | None = None,
        auras: list | None = None,
        merc: bool = True,
        goal: str | None = None,
    ) -> dict:
        """ "What should I improve": the sheet, the damage and the min-max plan of one character in one
        answer, with its weak spots (D388.1). `name` (a save) or `armory` (an online character's armory
        JSON, converted in memory, D386.1). Nothing new is worked out here: `sheet` is op_sheet's,
        `damage` is op_simulate's for this one build (against `target` when given) and `plan` is
        op_minmax_plan's, each exactly as the op alone gives it; `weak_spots` only reads them. Writes
        nothing. `goal` "mapping" (no target, the chat's default, D888.1): the plan is minmax_plan's for mapping and a
        Hell resistance is a weak spot only below the base maximum it counts up to (D888.2)."""
        if goal is not None and (goal != minmax.MAPPING or target is not None):
            raise Refused('goal must be "mapping" (a fight is a target)')
        ch = self._minmax_char(name, armory)
        try:
            sheet = self._sheet_with_party(
                ch, self._merc_party(ch), options=self._sheet_options(weapon_set, auras)
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        build: dict = {"armory": armory} if armory is not None else {"character": name}
        if weapon_set is not None:
            build["weapon_set"] = weapon_set
        if auras is not None:
            build["auras"] = auras
        damage = self.op_simulate([build], target)
        fight_target = None
        if (
            target is not None
        ):  # what the fight needs (D458.1): the plan and the weak spots judge by it
            fight_target = {
                k: target[k] for k in ("monster", "difficulty", "also") if k in target
            }
        plan = self.op_minmax_plan(
            name,
            skill,
            None,
            None,
            weapon_set,
            auras,
            merc,
            armory,
            None,
            fight_target,
            goal,
        )
        from . import review
        from . import simulate as sim

        row = review.skill_row(damage, plan["main_skill"]["skill"])
        top = None  # the best hit chance any attack rating reaches on this target (the game's own clamp)
        if damage.get("target") and row is not None:
            top = sim.hit_chance(
                10**9, 0, ch.level, int(damage["target"].get("level") or 0)
            )
        out = {
            "name": ch.name,
            "class": sheet["class"],
            "level": ch.level,
            "main_skill": dict(
                plan["main_skill"], level=plan["before"].get("skill_level")
            ),
            "weak_spots": review.weak_spots(
                sheet,
                plan,
                row,
                top,
                {"stat": ch.get_stat("statpts"), "skill": ch.get_stat("newskills")},
                (plan.get("target") or {}).get("resistances"),
                sheetmod.BASE_MAX_RES if plan.get("goal") == minmax.MAPPING else None,
            ),
            "sheet": sheet,
            "damage": damage,
            "plan": plan,
        }
        if (
            plan.get("goal") == minmax.MAPPING
        ):  # the goal it was judged for, as the Upgrades page says it (D888.1)
            out["goal"] = {
                "mapping": True,
                "up_to": sheetmod.BASE_MAX_RES,
                "note": MAPPING_NOTE,
            }
        if plan.get("target"):
            out["fight"] = plan["target"]
            try:
                card = gd_fights.card_for_target(
                    self.tables, target, sheet
                )  # the named fight's card (D468.2)
            except ValueError as e:  # a bad uber_difficulty (D493.1)
                raise Refused(str(e)) from e
            if card is not None:
                card.pop("detail", None)
                card["character"]["name"] = ch.name
                out["fight_card"] = card
        if armory is not None:
            out["online"] = True
        return out

    def op_upgrades(
        self,
        name: str,
        fight: str | None = None,
        start: int = 0,
        screens: dict | None = None,
        skill: str | None = None,
        weapon_set: int | None = None,
        merc: bool = True,
    ) -> dict:
        """The upgrade advisor (D861.1): the changes that help most for one goal, mapping and farming (no `fight`)
        or the boss fight page `fight` (its slug, D855.1), each measured alone against the character as it is
        (the planner's own options), judged by the goal rule (minmax.set_goal) and with the numbers before and
        after. In parts (D861.3): from part `start` with the `screens` the last call gave back; `next` is where the
        next call starts. Writes nothing."""
        _want(
            name=(name, str),
            fight=(fight, (str, type(None))),
            start=(start, int),
            weapon_set=(weapon_set, (int, type(None))),
        )
        from . import upgrades

        page = None
        if fight is not None:
            page = gd_bosspages.find(self.tables, fight)
            if page is None:
                raise Refused("no such boss fight page")
            ids = [m["id"] for m in page["monsters"]]
            goal = self._fight(
                {
                    "monster": ids[0],
                    "difficulty": gd_bosspages.DIFFICULTY,
                    "also": ids[1:],
                }
            )
        else:
            goal = minmax.MAPPING
        ctx, ws = self._minmax_ctx(name, skill, weapon_set, None, merc, None)
        minmax.set_goal(ctx, goal)
        keys = item_keys(ctx.items)
        mkeys = item_keys(ctx.merc.items) if ctx.merc is not None else []
        try:
            res = upgrades.advise(ctx, ws, keys, mkeys, start, screens)
        except (sheetmod.SheetError, upgrades.BadScreens) as e:
            raise Refused(str(e)) from e
        res.update(
            name=ctx.ch.name,
            main_skill=ctx.main,
            weapon_set=ws,
            notes={
                "corrupt": "A corruption is a roll of the cube (CubeMain.txt): the share shown is this outcome's.",
                "desecrate": forger.DESECRATION_ODDS,
                "fillers": "Gems, runes and jewels made new (a jewel with perfect rolls), or your own jewels from the "
                "inventory or stash, which move into the socket; what comes out goes to the stash.",
                "base": "The cube's upgrade recipe, in place, the item's rolls kept; its runes and gem are not taken "
                "from the character.",
                "perfect": "Every roll of the item at the top of its range.",
            },
        )
        if page is not None:
            res["goal"] = {
                "fight": page["slug"],
                "name": page["name"],
                "where": page["where"],
                "monsters": goal["monsters"],
                "resistances": goal["resistances"],
                "deals": goal["deals"],
                "note": goal["note"],
            }
        else:
            res["goal"] = {"mapping": True, "up_to": ctx.up_to, "note": MAPPING_NOTE}
        return res

    def op_fight_card(
        self,
        fight: str,
        name: str | None = None,
        armory: dict | None = None,
        difficulty: str | None = "hell",
        uber_difficulty: int | None = None,
    ) -> dict:
        """What endgame fight `fight` needs (gamedata.fights, D468.1): its damage per attack and skill, the
        resistances that count, and with a character (`name`, a save, or `armory`) what he takes per hit.
        `uber_difficulty` (0-2, D614.1): what it does to Diablo Clone's, Rathma's or Lucion's monsters (D493.1).
        Writes nothing."""
        _want(
            fight=(fight, str),
            difficulty=(difficulty, (str, type(None))),
            uber_difficulty=(uber_difficulty, (int, type(None))),
        )
        sheet = None
        if name is not None or armory is not None:
            ch, sheet = self._fight_sheet(name, armory)
        try:
            card = gd_fights.fight_card(
                self.tables, fight, difficulty, sheet, uber_difficulty
            )
        except ValueError as e:
            raise Refused(str(e)) from e
        if sheet is not None:
            card["character"]["name"] = ch.name
        return card

    def _fight_sheet(self, name: str | None, armory: dict | None):
        """The character and its sheet with its party, as a fight card counts it (D468.1)."""
        ch = self._minmax_char(name, armory)
        try:
            return ch, self._sheet_with_party(
                ch, self._merc_party(ch), options=self._sheet_options(None, None)
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e

    def _minmax_apply(self, name: str, steps: list, write: bool):
        _want(name=(name, str))
        if not isinstance(steps, list) or not steps or len(steps) > MINMAX_MAX_STEPS:
            raise Refused(
                f"steps must be a list of 1-{MINMAX_MAX_STEPS} {{key, changes}} from minmax_plan"
            )
        if write:
            p, ch, _items, cid = self._owner_for_write(name)
        else:
            (p, ch), cid = self.load_char(name), None
        if not isinstance(ch, Character):
            raise Refused("min-max is for a character")
        lists = {
            False: ch.items.items,
            True: ch.merc_items.items if ch.merc_items else [],
        }
        levels = {False: ch.level, True: None}
        owned = self._owned_jewels(ch)
        t = self.tables
        # gems and runes lying beside the jewels may fill a socket too, one off a stack (as item_edit takes them)
        for o, k in zip(ch.items.items, item_keys(ch.items.items)):
            if (
                k not in owned
                and o.mode == MODE_STORED
                and o.page in (PAGE_INVENTORY, PAGE_STASH)
                and not o.children
                and (o.compact or o.flag(FLAG_IDENTIFIED))
                and (is_gem_or_rune(t, o) or itemedit.stack_of(t, o)[0] is not None)
            ):
                owned[k] = o
        taken_keys: set = set()
        unstacked: dict = {}
        targets = []
        st_m = None
        for st in steps:
            if (
                not isinstance(st, dict)
                or set(st) - {"merc"} != {"key", "changes"}
                or not isinstance(st["key"], str)
                or not isinstance(st["changes"], dict)
            ):
                raise Refused(
                    "each step is {key, changes} (and merc: true for the mercenary's items)"
                )
            merc = _bool(st.get("merc", False), "merc")
            items = lists[merc]
            if merc and levels[True] is None:
                try:
                    st_m = (
                        self._merc_state(ch, self._merc_types())
                        if ch.merc_span is not None
                        else None
                    )
                except mercmod.MercError as e:
                    raise Refused(f"{ch.name}'s mercenary: {e}") from e
                if st_m is None:
                    raise Refused(f"{ch.name} has no mercenary")
                levels[True] = st_m["level"]
            keys = item_keys(items)
            if st["key"] not in keys:
                whose = f"{ch.name}'s mercenary" if merc else ch.name
                raise Refused(f"no item {st['key']} on {whose} (plan again)")
            it = items[keys.index(st["key"])]
            if any(it is x[0] for x in targets):
                raise Refused(f"item {st['key']} is in two steps")
            what = it.describe(self.tables, rolls=False)["name"]
            try:
                pl = itemedit.plan(self.tables, it, st["changes"], levels[merc], owned)
                new = itemedit.build(self.tables, it, pl)
            except (itemedit.EditError, forger.ForgeError) as e:
                raise Refused(f"{what}: {e}") from e
            if not pl.changes:
                raise Refused(f"{what}: nothing to change")
            # an owned jewel moves into one socket only; what comes out is kept, never gone (D327.3)
            if taken_keys & set(pl.taken):
                raise Refused(
                    f"{what}: stored item {sorted(taken_keys & set(pl.taken))[0]} is in two steps"
                )
            taken_keys.update(pl.taken)
            for (
                k,
                n,
            ) in (
                pl.unstacked.items()
            ):  # two steps may take from one stack, never more than it gives
                most = itemedit.stack_of(t, owned[k])[1]
                if unstacked.get(k, 0) + n > most:
                    raise Refused(
                        f"{what}: the stack {k} gives at most {most} for all steps together"
                    )
                unstacked[k] = unstacked.get(k, 0) + n
            if pl.removed and not pl.changes.get("unsocket_to"):
                raise Refused(
                    f"{what}: a min-max step never destroys what comes out of a socket "
                    "(unsocket_to: stash, inventory or cube)"
                )
            targets.append((it, new, merc, pl))
        # a stored item a step edits is not also put in a socket by a step (either order): which one wins is not clear
        target_ids = {id(it) for it, _n, _m, _p in targets}
        for k in sorted(taken_keys | set(unstacked)):
            if id(owned[k]) in target_ids:
                raise Refused(
                    f"stored item {k} is both edited and put in a socket: split it into two batches"
                )
        # every step at once: what the batch leaves worn (either weapon set, the mercenary's) must still be wearable;
        # one step may make another's upgraded base fit (a +Strength roll made perfect)
        after = {False: list(lists[False]), True: list(lists[True])}
        at = [
            next(j for j, x in enumerate(lists[merc]) if x is it)
            for it, _new, merc, _pl in targets
        ]
        for idx, (_it, new, merc, _pl) in zip(at, targets):
            after[merc][idx] = new
        for idx, (it, _new, merc, _pl) in zip(at, targets):
            if merc:
                problem = (
                    mercmod.edit_problem(
                        self.tables,
                        st_m["info"]["act"],
                        st_m["level"],
                        st_m["stats"],
                        lists[True],
                        after[True],
                        idx,
                    )
                    if it.mode == MODE_EQUIPPED and st_m is not None
                    else None
                )
            elif it.mode == MODE_EQUIPPED or (
                it.mode == MODE_STORED
                and it.page == PAGE_INVENTORY
                and self.tables.is_type(it.code, "char")
            ):
                problem = sheetmod.worn_edit_problem(
                    ch, self.tables, lists[False], after[False], idx
                )
            else:
                problem = None
            if problem:
                raise Refused(problem)
        # what comes out of the sockets goes in where the taken jewels and used-up stacks leave room, tried here
        # so a preview refuses a full grid as the write would (D327.3)
        drop = {id(owned[k]) for k in taken_keys}
        drop |= {
            id(owned[k])
            for k, n in unstacked.items()
            if (itemedit.decode(owned[k], t).quantity or 0) - n <= 0
        }
        work = [o for o in after[False] if id(o) not in drop]
        placed: list[tuple[Item, str]] = []
        for _it, _new, _merc, pl in targets:
            for c in pl.removed:
                out = self._unsocketed_item(c)
                placed.append(
                    (
                        out,
                        self._place_unsocketed(
                            work, out, pl.changes["unsocket_to"], ch.class_id
                        ),
                    )
                )
                work.append(out)
        return p, ch, cid, targets, owned, unstacked, placed

    def op_minmax_apply(self, name: str, steps: list) -> dict:
        """Make a minmax_plan: every step's item_edit changes, in place (the character's items and charms,
        and the mercenary's for steps with merc: true), one write and one backup. Owned jewels a step takes
        leave the grids; what comes out of a socket goes to its unsocket_to place, else the stash, inventory
        or cube (D327.3), and a step that would destroy one is refused."""
        p, ch, _cid, targets, owned, unstacked, placed = self._minmax_apply(
            name, steps, write=True
        )
        t = self.tables
        items = ch.items.items
        merc_items = list(ch.merc_items.items) if ch.merc_items else []
        before = [
            it.describe(
                t, None if merc else ch.level, class_id=None if merc else ch.class_id
            )
            for it, _, merc, _ in targets
        ]
        for it, new, merc, _ in targets:
            lst = merc_items if merc else items
            lst[lst.index(it)] = new
        moved, unsocketed = [], []
        for (
            _,
            _,
            _,
            pl,
        ) in targets:  # the owned jewels leave the grids first, so their room is free
            for k in pl.taken:
                items.remove(owned[k])
                moved.append(owned[k].describe(t, rolls=False)["name"])
        for (
            k,
            n,
        ) in (
            unstacked.items()
        ):  # one off a stack per filler taken from it, as item_edit does
            o = owned[k]
            left = (itemedit.decode(o, t).quantity or 0) - n
            if left <= 0:
                items.remove(o)
            else:
                try:
                    items[items.index(o)] = itemedit.build(
                        t, o, itemedit.plan(t, o, {"quantity": left})
                    )
                except itemedit.EditError as e:
                    raise Refused(
                        f"the stack could not be lowered to {left}: {e}"
                    ) from e
        for (
            out,
            where,
        ) in (
            placed
        ):  # then what came out goes in, where _minmax_apply found room (D327.3)
            unsocketed.append(
                {"name": out.describe(t, rolls=False)["name"], "to": where}
            )
            items.append(out)
        if any(merc for _, _, merc, _ in targets):
            ch.set_merc_items(merc_items)
        res = self._commit(
            [(p, ch.to_bytes())], "minmax_apply", {"name": name, "steps": steps}
        )
        keys, mkeys = item_keys(items), item_keys(merc_items)
        res["edited"] = [
            {
                "key": (
                    mkeys[merc_items.index(new)] if merc else keys[items.index(new)]
                ),
                **({"merc": True} if merc else {}),
                "before": b,
                "after": new.describe(
                    t,
                    None if merc else ch.level,
                    class_id=None if merc else ch.class_id,
                ),
            }
            for b, (_, new, merc, _) in zip(before, targets)
        ]
        if moved:
            res["moved_into_sockets"] = moved
        if unstacked:
            res["unstacked"] = dict(unstacked)
        if unsocketed:
            res["unsocketed"] = unsocketed
        return res

    def _place_unsocketed(self, items: list, it: Item, where: str, cid: int) -> str:
        """Put `it` in the first of `where` (one place or several, "inventory,stash,cube"), the stash, the
        inventory and the cube that has room (D327.3); refused (nothing written) when none has. Shared-stash
        tabs are skipped: they are another file."""
        tried, seen = [], set()
        for c in [
            *parse_places(where),
            *(parse_where(w) for w in ("stash", "inventory", "cube")),
        ]:
            if c.in_stash_file or (c.mode, c.page, c.location) in seen:
                continue
            seen.add((c.mode, c.page, c.location))
            try:
                self._place(items, it, c, cid, None, None, False)
            except Refused:
                tried.append(c.label)
                continue
            return c.label
        raise Refused(
            f"no room for {it.describe(self.tables, rolls=False)['name']} (out of a socket) in the "
            f"{', '.join(tried)}: make room, or plan again with that item in skip"
        )

    def op_merc_sheet(
        self, name: str, auras: list | None = None, character_auras: list | None = None
    ) -> dict:
        """The character's mercenary's effective stats (its aura, its gear, resistances per
        difficulty), each with its sources. `auras`: its own buffs to count as running;
        `character_auras`: the character's to count as running, whose auras reach the merc with its
        item auras (D636.1)."""
        _p, ch = self.load_char(name)
        st = self._merc_sheet_state(ch)
        return self._merc_sheet(
            ch,
            st,
            list(ch.merc_items.items) if ch.merc_items else [],
            auras,
            reach=self._char_reach(ch, character_auras),
        )

    def op_merc_whatif(
        self,
        name: str,
        item: dict,
        auras: list | None = None,
        character_auras: list | None = None,
    ) -> dict:
        """The merc's sheet before and after giving it an item (this character's, another one's, the
        shared stash's or a forge spec), in the slot the item goes to, and what changes. Writes nothing."""
        _p, ch = self.load_char(name)
        st = self._merc_sheet_state(ch)
        t = self.tables
        it, src, owner = self._whatif_item(name, item)
        worn = list(ch.merc_items.items) if ch.merc_items else []
        try:
            loc = mercmod.slot_for(t, st["info"]["act"], it)
            d = t.item(it.code)
            # the tables decide: flag bit 0 is also set on ordinary items a hireling wore
            if d and d.quest:
                raise mercmod.MercError("quest items cannot be given to a mercenary")
            cls = mercmod._type_class(t, it)
            if cls and cls not in mercmod.GEAR_RULES[st["info"]["act"]]["classes"]:
                raise mercmod.MercError(
                    mercmod.class_item_reason(cls, st["info"]["act"])
                )
        except mercmod.MercError as e:
            raise Refused(f"{it.describe(t)['name']}: {e}") from e
        new_items, off = sheetmod.place_on_merc(worn, it, loc, t)
        reach = self._char_reach(ch, character_auras)
        before = self._merc_sheet(ch, st, worn, auras, reach=reach)
        after = self._merc_sheet(
            ch, st, new_items, auras, watch=new_items[-1], reach=reach
        )
        notes = [
            f"takes off {o.describe(t)['name']} ({mercmod.SLOT_NAMES.get(o.location, o.location)})"
            for o in off
        ]
        if not after["watched"]["counted"]:
            notes.append(
                f"{it.describe(t)['name']} would give nothing: {after['watched']['reason']}"
            )
        res = {
            "name": ch.name,
            "mercenary": before["name"],
            "item": it.describe(t, st["level"]),
            "from": src,
            "slot": mercmod.SLOT_NAMES[loc],
            "changes": sheetmod.diff(before, after),
            "notes": notes,
            "counted": after["watched"]["counted"],
            "before": before,
            "after": after,
            "propose": None,
            "character": self._merc_whatif_character(ch, st, before, after),
        }
        if st["dead"]:
            notes.append("the mercenary is dead: revive it before giving it items")
        elif not after["watched"]["counted"]:
            pass
        elif src in ("forge", "new", "copy"):
            res["propose"] = {
                "op": "merc_equip",
                "args": {"name": ch.name, **self._spec_args(item, src)},
            }
        elif src not in ("self", "shared"):
            notes.append(
                "merc_equip moves items only from this character or the shared stash: give it a "
                "copy (copy = true) or move it there first"
            )
        elif it.mode != MODE_STORED:
            notes.append(f"it is worn ({it.where()}): take it off first")
        else:
            res["propose"] = {
                "op": "merc_equip",
                "args": {"name": ch.name, "owner": owner, "key": item["key"]},
            }
        return res

    def op_merc_rank(
        self, name: str, slot: str, top: int = mercrank.TOP, skill: str | None = None
    ) -> dict:
        """Every unique, set and runeword the character's mercenary can wear in `slot`, each measured as
        merc_whatif measures one item (its sheet with the item, the character's sheet through its auras) and
        ranked by the planner's order for mercenary items, for mapping and farming (D874.1-D874.4). Writes
        nothing."""
        _want(
            name=(name, str),
            slot=(slot, str),
            top=(top, int),
            skill=(skill, (str, type(None))),
        )
        try:
            loc = mercrank.slot_loc(slot)
        except mercrank.RankError as e:
            raise Refused(str(e)) from e
        t = self.tables
        _p, ch = self.load_char(name)
        st = self._merc_sheet_state(ch)
        act = st["info"]["act"]
        if loc == mercmod.LEFT and not mercmod.GEAR_RULES[act]["left"]:
            raise Refused(
                f"an act {act} mercenary has nothing in its left hand (its weapon takes both)"
            )
        worn = (
            list(ch.merc_items.items) if ch.merc_items else []
        )  # as merc_whatif takes them

        def check(it: Item) -> str | None:
            try:
                it_loc = mercmod.slot_for(t, act, it)
            except mercmod.MercError as e:
                return str(e)
            if it_loc != loc:
                return f"belongs in the {mercmod.SLOT_NAMES[it_loc]}"
            placed, _ = sheetmod.place_on_merc(worn, it, loc, t)
            return mercmod.worn_problems(
                t,
                act,
                st["level"],
                st["stats"],
                placed,
                equipped_only=False,
                bowless_quiver=False,
            ).get(len(placed) - 1)

        cands, left = mercrank.candidates(t, act, loc, check)
        ctx, _ws = self._minmax_ctx(name, skill, None, None, False, None)
        minmax.set_goal(ctx, minmax.MAPPING)
        reach = self._char_reach(ch, None)
        dead = st["dead"]
        goal = {k: v for k, v in ((minmax.UP_TO, ctx.up_to),) if v is not None}

        def merc_side(items: list) -> tuple[dict, list]:
            ms = self._merc_sheet(ch, st, items, None, reach=reach)
            return {**minmax.merc_summary(ms), **goal}, (
                [] if dead else sheetmod.merc_party(ms)
            )

        ms0 = self._merc_sheet(ch, st, worn, None, reach=reach)
        m0, party0 = (
            {**minmax.merc_summary(ms0), **goal},
            ([] if dead else sheetmod.merc_party(ms0)),
        )
        chars: dict = {}

        def char_side(party: list) -> dict:
            k = repr(party)
            if k not in chars:
                chars[k] = ctx.summary_of(party=party)
            return chars[k]

        c0 = char_side(party0)

        def measure(it: Item) -> tuple[dict, list]:
            new_items, _off = sheetmod.place_on_merc(worn, it, loc, t)
            m1, party = merc_side(new_items)
            c1 = c0 if party == party0 else char_side(party)
            cg, mg = minmax.gains(c0, c1), minmax.merc_gains(m0, m1)
            return {**cg, **mg}, (
                [
                    f"{ch.name}: {x}" for x in minmax.effects(c0, c1, cg)
                ]  # whose number it is
                + minmax.merc_effects(m0, m1, mg)
            )

        res = mercrank.rank(cands, measure, max(1, min(top, mercrank.MAX_TOP)))
        now = [o for o in worn if o.mode == MODE_EQUIPPED and o.location == loc]
        res.update(
            name=ch.name,
            mercenary=ms0["name"],
            act=act,
            level=st["level"],
            slot=mercmod.SLOT_NAMES[loc],
            now=[o.describe(t, st["level"])["name"] for o in now] or None,
            left_out=[
                {
                    "why": why,
                    "count": len(names),
                    "examples": names[: mercrank.EXAMPLES],
                }
                for why, names in sorted(left.items(), key=lambda kv: -len(kv[1]))
            ],
            ranked_by=mercrank.RANKED_BY,
            made_as=mercrank.MADE_AS,
        )
        if dead:
            res["note"] = (
                "the mercenary is dead: its auras count for nothing until it is revived"
            )
        return res

    def _merc_whatif_character(
        self, ch: Character, st: dict, before: dict, after: dict
    ) -> dict:
        """The character's sheet before and after a merc what-if (D289.1): the auras of the merc sheets
        just worked out (sheet.merc_party, as _merc_party takes them for the sheet, DECISIONS 66), none
        while the merc is dead. `changes` = the diff, each with the source lines of the mercenary's auras
        on that number after (and before, when one goes away)."""
        if st["dead"]:
            party_b = party_a = (
                [],
                "The mercenary is dead: its auras do not count until it is revived.",
            )
        else:
            party_b, party_a = (
                (sheetmod.merc_party(before), None),
                (sheetmod.merc_party(after), None),
            )
        try:
            cb = self._sheet_with_party(ch, party_b)
            ca = self._sheet_with_party(ch, party_a)
        except sheetmod.SheetError as e:
            return {
                "name": ch.name,
                "changes": [],
                "notes": [f"The character's sheet is not shown: {e}"],
            }
        changes = sheetmod.diff(cb, ca)
        if changes:
            src_b, src_a = sheetmod.merc_sources(cb), sheetmod.merc_sources(ca)
            for c in changes:
                s = src_a.get(c["stat"]) or []
                gone = [
                    x
                    for x in src_b.get(c["stat"]) or []
                    if x["from"] not in {y["from"] for y in s}
                ]
                if s or gone:
                    c["sources"] = s + [dict(x, gone=True) for x in gone]
        auras = [a for a in ca["auras"] if a.get("from") == "mercenary"]
        notes = [n for n in ca["notes"] if "mercenary" in n.lower()]
        return {
            "name": ch.name,
            "changes": changes,
            "auras": auras,
            "notes": notes,
            "before": cb,
            "after": ca,
        }

    def op_equip_item(
        self,
        name: str,
        owner: str | None = None,
        key: str | None = None,
        forge: dict | None = None,
        slot: str | None = None,
        weapon_set: int | None = None,
        code: str | None = None,
        quantity: int | None = None,
        sockets: int | None = None,
        ethereal: bool | None = None,
        copy: bool | None = None,
    ) -> dict:
        """Wear an item: from the character's inventory, stash or cube, the shared stash or another
        character (owner + key; copy = a copy of it, worn or not, the original stays), made by the item
        forge (forge = spec) or a new plain item (code, as item_add makes it). Whatever is in the slot,
        and the other hand's item when the two cannot be held together, goes back where the new item
        came from, or into this character's inventory (another character, a copy, the forge, a new
        item); no room there = refused, nothing written."""
        opts = self._sheet_options(weapon_set, None)
        p, ch = self.load_char(name)
        t = self.tables
        spec = self._item_spec(
            owner, key, forge, code, quantity, sockets, ethereal, copy
        )
        it, src, _owner = self._whatif_item(name, spec)
        if (
            src == "self"
        ):  # _whatif_item read its own copy; take the one in the list written back
            it = self._find(ch.items.items, key)
        if src in ("self", "shared", "other") and it.mode != MODE_STORED:
            raise Refused(
                "only an item in an inventory, stash or cube can be put on (it is already worn; "
                "copy = true puts on a copy)"
            )
        # the tables decide, not flag bit 0: it is also set on gear a hireling wore
        if t.item(it.code) and t.item(it.code).quest:
            raise Refused("quest items are not put on here")
        if not it.compact and not it.flag(FLAG_IDENTIFIED):
            raise Refused("the item is not identified")
        if slot is not None and not isinstance(slot, str):
            raise Refused("slot must be text")
        writes = []
        if (
            src == "shared"
        ):  # the stash the item is in: the softcore or the hardcore one
            sp, stash, src_items, _ = self._owner_for_write(_owner)
            it = self._find(src_items, key)
            back = self._container_of(it, True)
        elif src == "other":
            op_, other, src_items, _ = self._owner_for_write(owner)
            it = self._find(src_items, key)
            back = parse_where("inventory")
        elif src == "self":
            src_items = ch.items.items
            back = self._container_of(it, False)
        else:  # forge, new, copy: nothing leaves a file
            src_items = None
            back = parse_where("inventory")
        try:
            ws = opts.weapon_set or sheetmod.compute(ch, t)["weapon_set"]
            new_items, used, notes = sheetmod.place_for_whatif(
                t, ch, ch.items.items, it, slot, ws
            )
            worn = new_items[-1]
            check = sheetmod.compute(
                ch,
                t,
                items=new_items,
                options=sheetmod.Options(weapon_set=ws),
                watch=worn,
            )
        except sheetmod.SheetError as e:
            raise Refused(str(e)) from e
        if not check["watched"]["counted"]:
            why = check["watched"]["reason"]
            if not why.endswith(
                sheetmod.NO_BOW_BESIDE
            ):  # a quiver may be held alone; it gives nothing (D782.3)
                raise Refused(f"{it.describe(t)['name']}: {why}")
            notes.append(
                f"{it.describe(t)['name']} gives nothing until a bow of its kind is beside it: {why}"
            )
        kept = {id(x) for x in new_items}
        off = [o for o in ch.items.items if id(o) not in kept and o is not it]
        if src in ("shared", "other"):
            src_items.remove(it)
        ch.items.items[:] = new_items
        moved_to = []
        for o in off:
            if back.in_stash_file:
                self._place(src_items, o, back, 0, None, None, True)
                src_items.append(o)
            else:
                self._place(ch.items.items, o, back, ch.class_id, None, None, False)
                ch.items.items.append(o)
            moved_to.append({"item": o.describe(t)["name"], "to": back.label})
        belt_moved = self._evict_belt_overflow(ch)
        if belt_moved:
            notes.append(
                f"{len(belt_moved)} belt item{'s' if len(belt_moved) != 1 else ''} moved to "
                f"{', '.join(dict.fromkeys('the ' + lbl for _, lbl in belt_moved))}"
            )
        writes.append((p, ch.to_bytes()))
        if src == "shared":
            writes.append((sp, stash.to_bytes()))
        elif src == "other":
            writes.append((op_, other.to_bytes()))
        args = {"name": name, "slot": used, **self._spec_args(spec, src)}
        if weapon_set is not None:
            args["weapon_set"] = ws
        res = self._commit(writes, "equip_item", args)
        res.update(
            item=worn.describe(t, ch.level)["name"],
            slot=used,
            took_off=moved_to,
            notes=notes,
        )
        if belt_moved:
            res["belt_moved"] = [
                {"item": o.describe(t, rolls=False)["name"], "to": lbl}
                for o, lbl in belt_moved
            ]
        return res

    # ------------------------------------------------------------ shared stash
    # `hardcore` picks pd2_hc_shared.stash instead of pd2_shared.stash (D664.1); without the file it is refused.
    def op_stash_gold(self, gold: int, hardcore: bool = False) -> dict:
        hc = _bool(hardcore, "hardcore")
        p, st = self.load_stash(hc)
        st.require_mapped()
        st.gold = int(gold)
        return self._commit(
            [(p, st.to_bytes())],
            "stash_gold",
            {"gold": gold, **({"hardcore": True} if hc else {})},
        )

    def op_stash_currency(
        self, code: str, count: int, hardcore: bool = False, add: bool = False
    ) -> dict:
        """Set a shared-stash counter to `count`, or with `add` put `count` more on it, stopping at the most the
        game keeps in one counter (what does not fit is not added, as the game's own deposit does)."""
        hc = _bool(hardcore, "hardcore")
        add = _bool(add, "add")
        p, st = self.load_stash(hc)
        st.require_mapped()
        if not st.has_counter(code):
            raise Refused(f"{code!r} has no counter in this shared stash")
        if (
            not isinstance(count, int)
            or isinstance(count, bool)
            or count < (1 if add else 0)
        ):
            raise Refused(
                "count must be a whole number" + (" of at least 1" if add else "")
            )
        old = st.currency().get(code, 0)
        new = min(old + count, st.counter_max()) if add else count
        try:
            st.set_currency(code, new)
        except ValueError as e:
            raise Refused(str(e)) from e
        res = self._commit(
            [(p, st.to_bytes())],
            "stash_currency",
            {
                "code": code,
                "count": count,
                **({"add": True} if add else {}),
                **({"hardcore": True} if hc else {}),
            },
        )
        res.update(old=old, new=new, capped=add and old + count > new)
        return res

    def op_stash_counters(self, counts: dict, hardcore: bool = False) -> dict:
        """Set several shared-stash counters to a number each, in one write and one backup (the same rule as
        op_stash_currency: a number per counter, up to the most the game keeps in one counter)."""
        hc = _bool(hardcore, "hardcore")
        p, st = self.load_stash(hc)
        st.require_mapped()
        if not isinstance(counts, dict) or not counts:
            raise Refused(
                "counts must be a counter code with a number for each counter to set"
            )
        top = st.counter_max()
        for code, n in counts.items():
            if not st.has_counter(code):
                raise Refused(f"{code!r} has no counter in this shared stash")
            if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= top:
                raise Refused(f"{code!r}: a whole number from 0 to {top:,}")
        cur = st.currency()
        changes = {}
        for code, n in counts.items():
            changes[code] = [cur.get(code, 0), n]
            try:
                st.set_currency(code, n)
            except ValueError as e:
                raise Refused(str(e)) from e
        res = self._commit(
            [(p, st.to_bytes())],
            "stash_counters",
            {"counts": counts, **({"hardcore": True} if hc else {})},
        )
        res.update(changes=changes)
        return res

    def _place_first(
        self,
        items: list[Item],
        it: Item,
        places: list[Container],
        class_id: int,
        x: int | None,
        y: int | None,
        owner_is_stash: bool,
    ) -> Container:
        """Place `it` in the first of `places` with room; the place it went to. Refused when none has room."""
        if (x is not None or y is not None) and len(places) > 1:
            raise Refused("x/y go with one place")
        why = []
        for c in places:
            try:
                self._place(items, it, c, class_id, x, y, owner_is_stash)
                return c
            except Refused as e:
                if str(e) not in why:
                    why.append(str(e))
        if (
            len(places) > 1
            and all(c.in_stash_file for c in places)
            and all(w.startswith("no room") for w in why)
        ):
            first = why[0].split(" in the ")[0]
            tabs = [c.location for c in places]
            why_all = (
                f"{first} in any shared stash tab ({tabs[0]}-{tabs[-1]})"
                if tabs == list(range(tabs[0], tabs[-1] + 1))
                else f"{first} in shared tabs {', '.join(map(str, tabs))}"
            )
            raise Refused(why_all)
        raise Refused("; ".join(why) if why else "no room")

    def op_stash_take(
        self, owner: str, code: str, where: str = "inventory", hardcore: bool = False
    ) -> dict:
        """One item off a shared-stash counter (a rune, gem, key... kept as a number) into a character's
        inventory, stash or cube, or into a tab of that same shared stash (owner "shared" / "hc shared", where
        shared:<1-9>): the counter drops by one and a plain item is placed, in one write, so the item is never
        made without the counter paying for it. A character takes only from its own mode's shared stash."""
        hc = _bool(hardcore, "hardcore")
        _want(owner=(owner, str), code=(code, str), where=(where, str))
        into_stash = stash_owner(owner)
        if into_stash is not None and into_stash != hc:
            raise Refused(
                "a shared stash's counter fills a tab of that same shared stash"
                + (
                    " (this is the hardcore one)"
                    if hc
                    else " (this is the softcore one)"
                )
            )
        if (
            into_stash is not None
        ):  # one SharedStash: its tab gets the item, its counter pays for it
            sp, st, items, cid = self._owner_for_write(owner)
        else:
            p, obj, items, cid = self._owner_for_write(owner)
            if bool(obj.hardcore) != hc:
                raise Refused(
                    "a hardcore character uses the hardcore shared stash"
                    if obj.hardcore
                    else "a softcore character uses the softcore shared stash"
                )
            sp, st = self.load_stash(hc)
        st.require_mapped()
        if not st.has_counter(code):
            raise Refused(f"{code!r} has no counter in this shared stash")
        old = st.currency().get(code, 0)
        if old < 1:
            raise Refused(
                f"the {'hardcore ' if hc else ''}shared stash's counter of that item is 0"
            )
        d = self.tables.item(code)
        # a stackable item (an S14 rune, gem, key, essence, map...) is built as a stack of ONE: the counter pays
        # for one, never for build_item's default full stack
        one = 1 if d is not None and d.stackable and not d.compactsave else None
        try:
            it = build_item(
                self.tables, code, quantity=one, guid=random.getrandbits(32)
            )
        except ValueError as e:
            raise Refused(str(e)) from e
        c = self._place_first(
            items, it, parse_places(where), cid, None, None, into_stash is not None
        )
        items.append(it)
        st.set_currency(code, old - 1)
        writes = (
            [(sp, st.to_bytes())]
            if into_stash is not None
            else [(p, obj.to_bytes()), (sp, st.to_bytes())]
        )
        res = self._commit(
            writes,
            "stash_take",
            {
                "owner": owner,
                "code": code,
                "where": where,
                **({"hardcore": True} if hc else {}),
            },
        )
        res.update(
            old=old,
            new=old - 1,
            item=item_keys(items)[items.index(it)],
            placed={c.label: 1},
        )
        return res

    def stash_put_files(self, owner: str, hc: bool):
        """What stash_put reads and writes: (owner's file, owner, its items, shared-stash file, shared stash). For a
        shared-stash owner the owner IS the shared stash (one object: its tab items leave and its counters rise
        in the same file). Refused for the other mode's stash, or a format that is not mapped."""
        in_stash = stash_owner(owner)
        if in_stash is not None and in_stash != hc:
            raise Refused(
                "a shared stash's tab items go onto that same shared stash's counters"
                + (
                    " (this is the hardcore one)"
                    if hc
                    else " (this is the softcore one)"
                )
            )
        p, obj, items, _ = self._owner(owner)
        if in_stash is not None:
            sp, st = p, obj
        else:
            if bool(obj.hardcore) != hc:
                raise Refused(
                    "a hardcore character uses the hardcore shared stash"
                    if obj.hardcore
                    else "a softcore character uses the softcore shared stash"
                )
            sp, st = self.load_stash(hc)
        if not st.mapped:
            raise Refused(
                f"shared stash format {st.version} is not mapped; it is read-only"
            )
        return p, obj, items, sp, st

    def stash_put_plan(
        self,
        st: SharedStash,
        items: list[Item],
        owner: str,
        key: str | None,
        from_where: str | None,
    ) -> tuple[list[tuple[Item, str, int]], list[Item], dict[str, int]]:
        """What stash_put would move: ([(item, counter, how many)], the items of the grid looked at, {counter: how
        many added}). Refused, before anything changes, when nothing goes onto a counter or one would pass the most
        it holds."""
        if (key is None) == (from_where is None):
            raise Refused("give one item (key) or one grid (from_where)")
        t = self.tables
        if key is not None:
            it = self._find(items, key)
            code, qty = stash_counter_of(t, st, it)
            if code is None:
                raise Refused(
                    "that item has no counter in the shared stash (only plain runes, gems, keys, "
                    "essences, potions and white maps go on counters)"
                )
            matched, there = [(it, code, qty)], [it]
        else:
            src = self._bulk_place(owner, from_where)
            there = self._stored_in(items, src)
            if not there:
                raise Refused(f"nothing to move: the {src.label} is empty")
            matched = [(o, *stash_counter_of(t, st, o)) for o in there]
            matched = [m for m in matched if m[1] is not None]
            if not matched:
                raise Refused("nothing there goes on a shared-stash counter")
        totals: dict[str, int] = {}
        for _, code, qty in matched:
            totals[code] = totals.get(code, 0) + qty
        cur, top = st.currency(), st.counter_max()
        for code, n in totals.items():  # every counter checked before anything moves
            if cur.get(code, 0) + n > top:
                raise Refused(
                    f"the {_counter_label(t, code)} counter holds {cur.get(code, 0):,} and stops at "
                    f"{top:,} (adding {n:,} would pass the cap); nothing was moved"
                )
        return matched, there, totals

    def op_stash_put(
        self,
        owner: str,
        key: str | None = None,
        from_where: str | None = None,
        hardcore: bool = False,
    ) -> dict:
        """Plain counted items onto their shared-stash counters, as PD2's currency tab takes them: one item
        (`key`; a stack adds its whole quantity) or every such item of one grid (`from_where`; the rest stays where
        it is). The items leave their grid and the counters rise, in one write, so nothing is lost or made. All or
        nothing: when a counter would pass the most it holds, nothing moves. A character puts only onto its own
        mode's shared stash; a shared stash's own tab items go onto its own counters."""
        hc = _bool(hardcore, "hardcore")
        _want(
            owner=(owner, str),
            key=(key, (str, type(None))),
            from_where=(from_where, (str, type(None))),
        )
        p, obj, items, sp, st = self.stash_put_files(owner, hc)
        matched, there, totals = self.stash_put_plan(st, items, owner, key, from_where)
        cur = st.currency()
        for o, _, _ in matched:
            del items[next(i for i, x in enumerate(items) if x is o)]
        changes = {}
        for code, n in totals.items():
            changes[code] = [cur.get(code, 0), cur.get(code, 0) + n]
            st.set_currency(code, cur.get(code, 0) + n)
        writes = (
            [(sp, st.to_bytes())]
            if obj is st
            else [(p, obj.to_bytes()), (sp, st.to_bytes())]
        )
        res = self._commit(
            writes,
            "stash_put",
            {
                "owner": owner,
                **({"key": key} if key is not None else {"from_where": from_where}),
                **({"hardcore": True} if hc else {}),
            },
        )
        res.update(changes=changes, deposited=len(matched))
        if key is not None:
            res["added"] = matched[0][2]
        else:
            res["kept"] = len(there) - len(matched)
        return res
