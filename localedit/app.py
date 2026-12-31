"""BISburg, the app: its local web page (D-owner-2026-12-04-localedit.10, .12, .14, .15, .17).

`python -m localedit.app` starts a page on http://127.0.0.1:18572 (or the next free local port) and opens it in
the browser; a start that fails says why in a message box and writes startup.log. The player types a request;
the request is tried on a copy of the Save folder and the page shows what would change, from what to what
(rehearse.py); "Do it" writes through pd2save (backup, re-parse, gamecheck, refused while Game.exe runs, and
refused when the files changed since the plan); "Undo" puts the files back from the backups the last change made.

The Character tab (charview.py) draws the selected character with the item pictures of the player's own install;
its controls go the same way: tried on a copy, shown, written by "Do it".

The page is the app's window: when its last tab is closed the app stops, and the model with it (a tab polls at
least once a minute even hidden; a reload comes back within the grace). The model also sleeps after a while
without requests (frees the graphics card) and wakes on the next one.

Only this PC can reach it: it listens on 127.0.0.1, answers only Host 127.0.0.1/localhost on its own port (no DNS
rebinding), and every /api call needs the random token the page was served with (no other web page can make the
player's browser call it). Standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import os
import random
import secrets
import shutil
import socket
import tempfile
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pd2save import forge, itemedit, merc as mercmod, sheet as sheetmod
from pd2save.d2s import validate_name
from pd2save.items import CUBE_CODE, MODE_EQUIPPED, MODE_STORED, PAGE_INVENTORY
from pd2save.ops import (
    HC_SHARED,
    HC_STASH_FILE,
    MINMAX_MAX_STEPS,
    NOTHING_BACK,
    STASH_FILE,
    STASH_FILES,
    GameRunning,
    PartlyWritten,
    Refused,
    SaveManager,
    item_keys,
)

from . import (
    __version__,
    affixes,
    armory,
    catalog,
    charview,
    commands,
    engine,
    rehearse,
    winsys,
)
from .modelsrv import ModelServer, reserved_ports_help
from .resolve import Ask, Resolver
from .update import Updates

PORT = 18572
PORTS_TRIED = 10  # 18572 taken by another program or reserved by Windows (Hyper-V, WSL): the next free one
ISSUES = "https://github.com/spzz10/bisburg/issues"
HERE = Path(__file__).resolve().parent
MAX_BODY = 64 * 1024
STATIC = {
    "character.js": "text/javascript; charset=utf-8",
    "character.css": "text/css; charset=utf-8",
    "logo.svg": "image/svg+xml",
    "favicon.svg": "image/svg+xml",
    "fonts/inter.woff2": "font/woff2",
    "fonts/bricolage.woff2": "font/woff2",
}
TAB_STALE = 150  # seconds without a poll: the tab is gone (a hidden tab still polls once a minute)
GRACE = (
    8  # seconds after the last tab left before the app stops (a reload is back by then)
)
PATCH_POLL = 10  # seconds between looks at the install's game data (a PD2 update made while the app is open)
FIRST_TAB = 300  # seconds to wait for the first tab (the browser did not open the page): then stop


def _template_source() -> Path | None:
    for p in (
        HERE / "templates" / "level1.d2s",
        HERE.parent / "deploy" / "bisburg" / "templates" / "level1.d2s",
    ):
        if p.exists():
            return p
    return None


def _why_not(c: dict) -> dict:
    """A character that does not open: the reason in plain words for the list (never level null)."""
    if c.get("editable") is not False:
        return {}
    err = str(c.get("error") or "")
    if c.get("renamed"):  # the fix is a name (the file's, or its old one), not a backup
        internal, stem = c.get("name"), Path(str(c.get("file") or "")).stem
        out = {"detail": err[:300], "backups": False, "file": c.get("file")}
        try:
            validate_name(stem)
        except ValueError:
            return {
                **out,
                "error": f"The name inside this save is {internal}, not its file name, and {stem!r} is not a "
                "name the game allows (2 to 15 letters, at most one - or _ in the middle). Rename "
                f"the file to such a name, or back to {internal}.",
            }
        return {
            **out,
            "rename": stem,
            "error": f"The name inside this save is {internal}, not its file name {stem} (was "
            f"the file renamed?). Name it {stem} to open it, or give the file back its old name.",
        }
    why = (
        "This save could not be read: it is damaged or cut short, or it is from a game version "
        "the app does not know."
    )
    return {"error": why, "detail": err[:300], "backups": True}


def _os_reason(e: OSError) -> str:
    """A Windows file error in plain words, never "PermissionError: [WinError 32] ..."."""
    win, no = getattr(e, "winerror", None), e.errno
    if win in (32, 33) or no == errno.EBUSY:  # sharing / lock violation
        return (
            "a save file is in use by another program (antivirus, OneDrive or a backup tool?). "
            "Wait a moment or pause that program, then try again"
        )
    if no == errno.ENOSPC or win in (39, 112):
        return "the disk is full. Free some space, then try again"
    if win == 5 or no in (errno.EACCES, errno.EPERM):
        return (
            "Windows refused access to a save file (antivirus, OneDrive, or a read-only file or folder?). "
            "Allow BISburg or pause that program, then try again"
        )
    what = e.strerror or "an error"
    return f"Windows could not write a save file ({what}). Try again"


def _unsaved(s) -> dict:
    """The Character tab's step the stop left unwritten (its page index), so the tab keeps that change and those after."""
    page = getattr(s, "page", None)
    return {"unsaved_from": page} if page is not None else {}


def _find_where(r: dict) -> str:
    """Where a Find in saves hit is, in words: "Paladin · equipped head", "Shared stash · tab 3 (0,0)"."""
    who = {"shared": "Shared stash", HC_SHARED: "Hardcore shared stash"}.get(
        r.get("owner"), str(r.get("owner"))
    )
    c, slot, at = (
        r.get("container"),
        r.get("slot") or "",
        f"({r.get('x')},{r.get('y')})",
    )
    if c == "equipped":
        c = slot if slot.startswith("swap ") else f"equipped {slot}"
    elif c == "mercenary":
        c = f"mercenary {slot}".strip()
    elif c == "golem":
        c = "Iron Golem"
    elif c in ("inventory", "stash", "cube"):
        c = f"{c} {at}"
    elif c == "shared":
        c = f"tab {r.get('tab')} {at}"
    elif c == "currency":
        c = f"counter × {r.get('count')}"
    return f"{who} · {c}"


def _perfect_steps(mgr: SaveManager, name: str) -> tuple[str, list[dict], int]:
    """Perfect rolls (the Character tab, no model): the character's name, a minmax_apply step for each worn item
    (both weapon sets), inventory charm and hired mercenary's worn item with a variable roll below its best (every
    such roll set to its best, nothing else), and how many items were looked at. Needs no skills: minmax_plan does
    (its main skill), and it leaves out the weapon set not in use. A roll is never lowered and never guessed: one
    saved outside its range on the better side (an older season's roll) and one whose value cannot be told stay."""
    t = mgr.tables
    _, ch = mgr.load_char(name)
    groups = [(ch.items.items, False, ch.level)]
    if (
        ch.expansion
        and ch.merc_span is not None
        and ch.merc_items
        and ch.merc_items.items
    ):
        try:
            hired = mgr._merc_state(ch, mgr._merc_types()) is not None
        except (
            Refused,
            mercmod.MercError,
        ):  # its type is not in this build's tables: minmax_apply refuses it too
            hired = False
        if hired:
            groups.append((ch.merc_items.items, True, None))
    out: list[dict] = []
    seen = 0
    for items, merc, level in groups:
        for k, it in zip(item_keys(items), items):
            if not (
                it.mode == MODE_EQUIPPED
                or (
                    not merc
                    and it.mode == MODE_STORED
                    and it.page == PAGE_INVENTORY
                    and t.is_type(it.code, "char")
                )
            ):
                continue
            if sheetmod._unidentified(it):
                continue
            seen += 1
            try:
                reading = itemedit.read_rolls(t, itemedit.decode(it, t))
                keys = [
                    r.key
                    for r in reading.rolls
                    if r.editable and itemedit.below_best(r)
                ]
                if not keys:
                    continue
                pl = itemedit.plan(
                    t, it, {"perfect": keys}, level, view=False, reading=reading
                )
            except (
                itemedit.EditError,
                forge.ForgeError,
            ):  # an item the editor cannot change: left as it is
                continue
            if pl.changes:
                out.append(
                    {
                        "key": k,
                        "changes": pl.changes,
                        **({"merc": True} if merc else {}),
                    }
                )
    return (
        ch.name,
        out[:MINMAX_MAX_STEPS],
        seen,
    )  # (a full inventory of charms: a second press does the rest)


def _save_key(p: Path) -> str:
    """A Save folder as one string, however it is spelled (case on Windows, a trailing slash, `..`)."""
    return os.path.normcase(str(Path(p).resolve()))


class App:
    def __init__(
        self,
        port: int = PORT,
        save_dir: str | None = None,
        game_dir: str | None = None,
        llama_dir: str | None = None,
        model_url: str | None = None,
        data_dir: str | None = None,
        tables_dir: str | None = None,
    ):
        self.port = port
        self.data = Path(data_dir) if data_dir else winsys.data_dir()
        self.data.mkdir(parents=True, exist_ok=True)
        self.cfg_path = self.data / "config.json"
        self.cfg_error = (
            ""  # config.json is there but unreadable: said, never overwritten
        )
        cfg = self._read_cfg()
        self.tables_dir = tables_dir
        game = (
            Path(game_dir or cfg.get("game_dir") or "")
            if (game_dir or cfg.get("game_dir"))
            else winsys.find_game()
        )
        # a Save folder given or chosen on the page stays (pinned); else the one the game wrote last
        pin = save_dir or (
            cfg.get("save_dir") if isinstance(cfg.get("save_dir"), str) else None
        )
        self.save_pinned = bool(save_dir) or bool(pin and Path(pin).is_dir())
        save = (
            Path(pin)
            if self.save_pinned
            else (winsys.save_dir_for(game) if game else None)
        )
        if (
            pin and not self.save_pinned and not self.cfg_error
        ):  # a chosen Save folder that is gone
            self.save_cfg(drop=("save_dir",))
        tpl = _template_source()
        if tpl:
            (self.data / "templates").mkdir(exist_ok=True)
            dst = self.data / "templates" / tpl.name
            if not dst.exists():
                shutil.copy2(tpl, dst)
        self.rv: Resolver | None = None
        self.tables_gen = 0  # tables read so far: the Character tab re-reads its character on a change
        # the catalog the two below were made from: each entry's place in it, its label and searched words
        self._labels_of: catalog.Catalog | None = None
        self._index: dict[int, int] = {}
        self._labels: dict[catalog.Entry, tuple[str, str]] = {}
        self.trial = (
            rehearse.Trial()
        )  # the Character tab's tried copy, kept between its changes
        self.save_problem = ""
        self.plans: dict[str, dict] = {}
        self.last: dict | None = (
            None  # the last change made: {"restore": [(name, backup)], "lines": [...]}
        )
        self.selected: str | None = cfg.get("selected")
        self._open(game, save)
        self.model_url = model_url
        llama = Path(llama_dir) if llama_dir else HERE.parent.parent / "llama"
        self.model = ModelServer(
            self.data, llama if llama.exists() else None, cfg.get("model")
        )
        self.updates = Updates(bool(cfg.get("updates", True)))
        self.idle_minutes = int(cfg.get("idle_minutes", 10))
        self.token = secrets.token_urlsafe(24)
        self.work = threading.Lock()  # one request at a time against the Save folder
        self.pics = threading.Lock()  # one reader of the install's pictures at a time
        self.server: ThreadingHTTPServer | None = None
        self.tabs: dict[str, float] = {}
        self.ever_tab = False
        self.left_at: float | None = None
        self.started = time.time()
        self.stopping = False
        self._fp_seen: str | None = (
            None  # a new install fingerprint seen on the last check (followed once it holds)
        )
        self._fp_checked = 0.0  # when _patch_tick last looked

    # ------------------------------------------------------------ config
    def _read_cfg(self) -> dict:
        """The saved settings. A file that is there but cannot be read is reported (cfg_error) and treated as
        empty for this run; save_cfg then leaves it alone, so the player's hand edits are never lost."""
        if not self.cfg_path.exists():
            self.cfg_error = ""
            return {}
        try:
            cfg = json.loads(self.cfg_path.read_text(encoding="utf-8-sig"))
            if not isinstance(cfg, dict):
                raise ValueError("it is not a {...} object")
        except (OSError, ValueError) as e:
            self.cfg_error = (
                f"The settings file {self.cfg_path} could not be read ({e}). BISburg does not change "
                "it while it is broken: fix it in a text editor or delete it, then start BISburg again."
            )
            return {}
        self.cfg_error = ""
        return cfg

    def save_cfg(self, drop: tuple[str, ...] = (), **kw) -> bool:
        cfg = self._read_cfg()
        if self.cfg_error:
            return False
        for k in drop:
            cfg.pop(k, None)
        cfg.update(kw)
        self.cfg_path.write_text(json.dumps(cfg, indent=1))
        return True

    # ------------------------------------------------------------ the game and its Save folder
    def _open(self, game: Path | None, save: Path | None) -> None:
        """Use this game folder and Save folder: set the problem the page shows when they are not usable."""
        self.game, self.save = game, save
        self.trial.close()
        self.problem, self.problem_kind = "", ""
        if save and save.is_dir():
            pass
        elif not game or not winsys.is_pd2(game):
            self.problem_kind = "no_game"
            self.problem = (
                (
                    f"The game folder in the settings, {game}, is not a Project Diablo 2 folder. "
                    if game
                    else "Project Diablo 2 was not found. "
                )
                + "Paste the folder it is installed in (the one with Game.exe and the ProjectD2 folder), "
                "for example D:\\Games\\Diablo II."
            )
        else:
            self.problem_kind = "no_save"
            self.problem = (
                f"Project Diablo 2 is in {game}, but it has no Save folder yet ({save}). Start PD2 "
                "once and make a character, then press Try again."
            )
        tables = None
        if (
            self.tables_dir and not self.problem
        ):  # development: a fixed table set instead of the install's
            from pd2save.tables import load_tables

            tables = load_tables(self.tables_dir)
        self.mgr = (
            SaveManager(
                save,
                game,
                self.data,
                tables=tables,
                game_running=winsys.game_running,
                backup_dir=self._backups_for(save),
            )
            if not self.problem
            else None
        )
        self.rv = None
        self.tables_state = "loading" if self.mgr else "none"
        self.tables_note = ""
        self._check_save()

    def _backups_for(self, save: Path) -> Path:
        """The backups folder of this Save folder: data/backups for the one it was made for (backups_home in the
        config, the Save folder the builds before this one opened), data/backups-<hash> for any other, so two Save
        folders never mix their backups (same-named characters, the shared stash)."""
        key = _save_key(save)
        cfg = self._read_cfg()
        if self.cfg_error and "backups_home" not in cfg:
            return self.data / "backups"
        home = cfg.get("backups_home")
        home = _save_key(Path(home)) if isinstance(home, str) and home else ""
        if not home:
            old = self.data / "backups"
            if old.is_dir() and any(old.iterdir()):
                prev = (
                    cfg.get("save_dir") if isinstance(cfg.get("save_dir"), str) else ""
                )
                prev = prev or (
                    str(winsys.legacy_save_dir_for(self.game)) if self.game else ""
                )
                home = _save_key(Path(prev)) if prev else key
            else:
                home = key
            self.save_cfg(backups_home=home)
        if key == home:
            return self.data / "backups"
        return (
            self.data / f"backups-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:10]}"
        )

    def _check_save(self) -> str:
        """Probe whether BISburg can create files in the Save folder; report protected folders, not transient errors."""
        if self.mgr is None:
            self.save_problem = ""
            return ""
        save = self.mgr.save_dir
        e = winsys.can_write(save)
        if e is None or not winsys.is_access_error(e):
            self.save_problem = ""
            return ""
        if winsys.under_program_files(save):
            self.save_problem = (
                f"Windows does not let BISburg change files in {save}: it is under Program Files, which only "
                "programs started as administrator may write to. Press Quit, then start BISburg with a right-click "
                "and Run as administrator, or move Project Diablo 2 to a folder outside Program Files (for example "
                "C:\\Games\\Diablo II). Until then nothing can be saved."
            )
        else:
            self.save_problem = (
                f"Windows does not let BISburg change files in {save} (access was denied). Check that the folder is "
                "not read-only and that Windows Security (Controlled folder access) or your antivirus allows BISburg, "
                "then press Check again. Until then nothing can be saved."
            )
        return self.save_problem

    def save_check(self) -> dict:
        with self.work:
            p = self._check_save()
        return {"ok": not p, "save_problem": p}

    def _write_reason(self, e: OSError, targets: set[str] | None = None) -> str:
        """A file-write error in plain words (no trailing period), naming a protected Save folder or read-only file."""
        if not winsys.is_access_error(e) or not self.mgr:
            return _os_reason(e)
        prob = self._check_save()
        if prob:
            return prob.rstrip(".")
        want = set(targets or ())
        for fn in (getattr(e, "filename", None), getattr(e, "filename2", None)):
            if fn:
                try:
                    p = Path(fn)
                    if p.parent.resolve() == self.mgr.save_dir.resolve():
                        want.add(p.name)
                except OSError:
                    pass
        if want:
            ro = winsys.read_only_files(self.mgr.save_dir, only=want)
            if ro:
                one = len(ro) == 1
                return (
                    f"{_and(ro)} {'is' if one else 'are'} marked read-only: in Windows Explorer right-click "
                    f"{'it' if one else 'each file'}, choose Properties, clear Read-only, then try again"
                )
        return _os_reason(e)

    def _follow_patch(self) -> None:
        """A PD2 patch or new season since the last start: read the install's new tables and use them.
        The pinned set stays until then, so without this check the app kept reading the old build's
        tables and the new items, skills and stats (and characters saved with them) did not open."""
        if self.tables_dir or not self.mgr or not self.mgr.game_dir:
            return
        from pd2save import tablesets
        from pd2save.tables import extract_tables, install_mpqs, tables_fingerprint

        root = self.mgr.data_dir / "tables"
        sets = tablesets.TableSets(root)
        old = sets.active()
        if not old:  # first start: loading the tables pins the install's own set
            return
        try:
            fp = tables_fingerprint(install_mpqs(self.mgr.game_dir))
        except FileNotFoundError:
            return
        if fp == old:
            return
        extract_tables(self.mgr.game_dir, root)
        sets.pin(fp, "game updated")
        self.mgr._tables = None
        self.tables_note = (
            "Project Diablo 2 was updated: the app read the game's new tables."
        )

    def _install_fp(self) -> str | None:
        """The fingerprint of the install's game data as it is now; None in development (a fixed table set), with
        no game folder, or while the launcher has pd2data.mpq out of place in the middle of a patch."""
        if self.tables_dir or not self.mgr or not self.mgr.game_dir:
            return None
        from pd2save.tables import install_mpqs, tables_fingerprint

        try:
            return tables_fingerprint(install_mpqs(self.mgr.game_dir))
        except OSError:  # FileNotFoundError among them
            return None

    def _pinned_fp(self) -> str | None:
        """The fingerprint of the table set the app reads (None before the first load pinned one)."""
        if not self.mgr:
            return None
        from pd2save import tablesets

        try:
            return tablesets.TableSets(self.mgr.data_dir / "tables").active()
        except (OSError, ValueError):
            return None

    def _patched(self) -> bool:
        """PD2 was updated since the app read its tables: a write now would use the old build's tables."""
        fp = self._install_fp()
        if fp is None:
            return False
        pinned = self._pinned_fp()
        return pinned is not None and fp != pinned

    def _not_now(self) -> str | None:
        """Why nothing may be written now (the game's tables are being read again, or are out of date), or None."""
        if self.tables_state == "loading":
            return (
                "BISburg is reading Project Diablo 2's tables after a game update. Press again in a moment. "
                "Nothing was written."
            )
        if (
            self.tables_state == "error"
        ):  # the read failed: no reload comes by itself, Try again starts one
            return (
                self.problem.rstrip(". ") + ". "
                if self.problem
                else "The game's tables could not be read: "
            ) + "Press Try again. Nothing was written."
        if self._patched():
            return (
                "Project Diablo 2 was updated since BISburg read its tables. BISburg reads the new ones within a "
                "few seconds; press again then. Nothing was written."
            )
        return None

    def _patch_tick(self, now: float) -> None:
        """Follow a PD2 update made while the app is open: once the install's game data differs from the table set
        in use on two checks in a row, PATCH_POLL apart (the launcher may still be writing), read the new tables.
        The watch thread never takes self.work: the read runs on its own thread, as at start-up, and state() and
        the Character and chat requests say "Still reading" at once instead of waiting for it. Each request that
        reads self.rv binds it once, so setting it to None here never leaves one holding None."""
        if now - self._fp_checked < PATCH_POLL:
            return
        self._fp_checked = now
        if (
            not self.mgr
            or self.tables_dir
            or self.tables_state != "ready"
            or self.work.locked()
        ):
            return
        fp = self._install_fp()
        if fp is None or fp == self._pinned_fp():
            self._fp_seen = None
            return
        if (
            fp != self._fp_seen
        ):  # first seen: the next check tells whether the launcher is done
            self._fp_seen = fp
            return
        if (
            self.tables_state != "ready" or self.work.locked()
        ):  # a request came in meanwhile: the next check
            return
        self.tables_state, self.rv, self._fp_seen = "loading", None, None
        threading.Thread(target=self._load_tables, daemon=True).start()

    def _load_tables(self) -> None:
        if not self.mgr:
            return
        try:
            with self.work:
                self._follow_patch()
                self.rv = Resolver(self.mgr)
                self.rv.characters()
            self.tables_gen += 1
            self.tables_state = "ready"
        except Exception as e:
            log = startup_log(self.data, "reading the game's tables")
            self.tables_state = "error"
            self.problem_kind = "tables"
            self.problem = f"The game's tables could not be read: {e}" + (
                f" (the full error is in {log})" if log else ""
            )

    def retry_tables(self) -> dict:
        """Try again on the problem card after a tables error (PD2 was still updating, or had its files open)."""
        if self.tables_state != "error" or not self.mgr:
            return {"ok": True}
        self.problem, self.problem_kind = "", ""
        self.tables_state = "loading"
        if not self.tables_dir:  # development: the fixed table set stays
            self.mgr._tables = None
        threading.Thread(target=self._load_tables, daemon=True).start()
        return {"ok": True}

    def use_game_dir(self, path) -> dict:
        """The player pasted the game folder into the problem card: check it, keep it, load its characters."""
        raw = str(path or "").strip().strip('"').strip("'").strip()
        if not raw:
            return {"error": "Paste the Project Diablo 2 folder first."}
        game = Path(raw).expanduser()
        if game.is_file():  # Game.exe or a shortcut target was pasted
            game = game.parent
        if (
            not winsys.is_pd2(game)
            and game.name.lower() in ("save", "projectd2")
            and winsys.is_pd2(game.parent)
        ):
            game = game.parent  # its Save or ProjectD2 folder was pasted
        if not game.is_dir():
            return {"error": f"There is no folder {game} on this PC."}
        if not winsys.is_pd2(game):
            return {
                "error": f"{game} is not a Project Diablo 2 folder: it has no ProjectD2\\ProjectDiablo.dll. "
                "Pick the folder with Game.exe and the ProjectD2 folder in it."
            }
        save = winsys.save_dir_for(game)
        if self.rv and self.game and str(self.game) == str(game) and self.save == save:
            return {"ok": True}
        if not save.is_dir():
            if self.mgr is not None:  # the Save folder open now stays open
                return {
                    "error": f"Project Diablo 2 is in {game}, but it has no Save folder yet ({save}). Start PD2 "
                    "once and make a character first."
                }
            with self.work:
                self._open(
                    game, save
                )  # first set-up: the card asks for a character instead of the folder
            return {"error": self.problem}
        with self.work:
            self.save_pinned = False  # the Save folder this install wrote last, not one of another install
            self._open(game, save)
            self.last, self.plans, self.selected = None, {}, None
        saved = (
            False
            if self.cfg_error
            else self.save_cfg(drop=("save_dir",), game_dir=str(game))
        )
        threading.Thread(target=self._load_tables, daemon=True).start()
        return {"ok": True, "saved": saved}

    def use_save_dir(self, path) -> dict:
        """The player picked the other Save folder of this install (its VirtualStore copy, or back): open it and keep
        it chosen. Only a Save folder of the install open now is taken."""
        raw = str(path or "").strip().strip('"').strip("'").strip()
        try:
            want = _save_key(Path(raw)) if raw else ""
        except (OSError, ValueError):
            want = ""
        chosen = next(
            (
                d
                for d in winsys.save_dirs_of(self.game)
                if want and _save_key(d) == want
            ),
            None,
        )
        if chosen is None:
            return {
                "error": "That is not a Save folder of this Project Diablo 2 install."
            }
        if self.save and _save_key(chosen) == _save_key(self.save):
            return {"ok": True}
        with self.work:
            self.save_pinned = True
            self._open(self.game, chosen)
            self.last, self.plans, self.selected = None, {}, None
        saved = False if self.cfg_error else self.save_cfg(save_dir=str(chosen))
        threading.Thread(target=self._load_tables, daemon=True).start()
        return {"ok": True, "saved": saved}

    # ------------------------------------------------------------ start-up
    def warm(self) -> None:
        """Load (on first run: extract) the game's tables, find the graphics card, start the model if it is
        there, ask GitHub for a newer release (when allowed)."""
        self.updates.check()
        self._load_tables()
        if not self.model_url:
            self.model.detect_gpus()
            self.model.start()

    def model_ready(self) -> bool:
        return bool(self.model_url) or self.model.state == "running"

    def url(self) -> str:
        return self.model_url or self.model.url

    # ------------------------------------------------------------ the page is the window
    def seen(self, tab: str | None) -> None:
        if tab:
            self.tabs[str(tab)[:40]] = time.time()
            self.ever_tab = True
            self.left_at = None

    def bye(self, tab: str | None) -> dict:
        self.tabs.pop(str(tab or "")[:40], None)
        if not self.tabs:
            self.left_at = time.time()
        return {"ok": True}

    def watch(self) -> None:
        """Stop the app when its page is gone; put the model to sleep when idle; look for updates."""
        while not self.stopping:
            time.sleep(2)
            now = time.time()
            for k, t in list(self.tabs.items()):
                if now - t > TAB_STALE:
                    self.tabs.pop(k, None)
                    if not self.tabs:
                        self.left_at = now
            if not self.tabs:
                if (self.ever_tab and self.left_at and now - self.left_at >= GRACE) or (
                    not self.ever_tab and now - self.started > FIRST_TAB
                ):
                    self._shutdown()
                    return
            try:
                self._patch_tick(now)
            except (
                Exception
            ):  # the watch loop never dies over it: the next check looks again
                pass
            if not self.model_url and not self.work.locked():
                self.model.sleep_if_idle(self.idle_minutes)
            self.updates.check()

    # ------------------------------------------------------------ api
    def state(self) -> dict:
        chars, gone = [], []
        rv = self.rv  # bound once: a PD2 update followed meanwhile sets self.rv to None
        if rv is not None:
            with self.work:
                listed = rv.characters()
                chars = [
                    {
                        **{
                            k: c.get(k)
                            for k in (
                                "name",
                                "class",
                                "level",
                                "hardcore",
                                "died",
                                "mercenary",
                            )
                        },
                        "editable": c.get("editable") is not False,
                        **_why_not(c),
                    }
                    for c in listed
                ]
                # a save renamed in Windows still holds its character under its old name: that one is not gone
                inside = {
                    str(c.get("name") or "").lower() for c in listed if c.get("renamed")
                }
                gone = [
                    g for g in rv.mgr.gone_files() if g["name"].lower() not in inside
                ]
        # while the tables are read (start-up, a PD2 update) the list is empty: the selection stays as it is
        if rv is not None and self.selected not in [
            c["name"] for c in chars if c["editable"]
        ]:
            self.selected = next((c["name"] for c in chars if c["editable"]), None)
        other = ""
        if (
            self.game and self.save
        ):  # the install's other Save folder with characters in it, for the page's switch
            here = _save_key(self.save)
            other = next(
                (
                    str(p)
                    for p in winsys.save_candidates(self.game)
                    if _save_key(p) != here
                ),
                "",
            )
        return {
            "version": __version__,
            "characters": chars,
            "gone": gone,
            "selected": self.selected,
            "save_dir": str(self.save or ""),
            "save_pinned": self.save_pinned,
            "save_other": other,
            "data_dir": str(self.data),
            "game_running": winsys.game_running() if self.mgr else False,
            "tables": self.tables_state,
            "tables_note": self.tables_note,
            "tables_gen": self.tables_gen,
            "model": {"state": "running", "external": True}
            if self.model_url
            else self.model.status(),
            "problem": self.problem,
            "problem_kind": self.problem_kind,
            "save_problem": self.save_problem,
            "game_dir": str(self.game or ""),
            "config_error": self.cfg_error,
            "can_undo": bool(self.last),
            "updates": self.updates.status(),
            "idle_minutes": self.idle_minutes,
            "classes": commands.CLASSES,
        }

    def plan(
        self, text: str | None, selected: str | None, cmds: list | None = None
    ) -> dict:
        """A request in the player's words (the model reads it) or, from the new-character form, commands."""
        rv = self.rv
        if rv is None:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        if selected:
            self.selected = selected
            self.save_cfg(selected=selected)
        text = " ".join(str(text or "").split())[:500]
        more = False
        if cmds is None and text:
            imp = armory.spot(
                text
            )  # "import <name or link>": read in code, the model is not asked
            if imp:
                cmds, more = [imp[0]], imp[1]
            else:  # "rare amulet with +2 skills and 20 strength": read in code as well
                fc = affixes.spot(text)
                if fc:
                    cmds = [fc]
        if cmds is not None:
            if not isinstance(cmds, list) or not cmds or len(cmds) > 4:
                return {"error": "bad commands"}
            for c in cmds:
                bad = commands.check(c)
                if bad:
                    return {"error": bad}
            t0 = time.time()
            for c in cmds:  # fetched before the lock is taken: the trial below reads the kept answer
                if c["do"] == "import":
                    try:
                        armory.both(str(c["from"]).strip()[:300])
                    except armory.ArmoryError:
                        pass  # the trial says why
            with self.work:
                pl = rehearse.rehearse(rv, cmds, self.selected)
            out = self._plan_out(
                pl,
                round(time.time() - t0, 2),
                [],
                {"cmds": cmds, "selected": self.selected},
            )
            if more and pl.steps:
                out["note"] = (
                    "I read only the import from that. Ask for the rest once it is saved: the new "
                    "character is then the selected one."
                )
            return out
        if not text:
            return {"error": "Type what you want to change."}
        if not self.model_url and not self.model.wake():
            if (
                self.model.state == "starting"
            ):  # a slow first load: it keeps going, nothing failed
                return {
                    "error": "The model is still loading on this PC (slow disks, PCs without a graphics card and "
                    "antivirus scans can take up to 10 minutes). Send your message again once the top "
                    "of the page says model ready."
                }
            return {
                "error": "The model is not running"
                + (f": {self.model.error}" if self.model.error else ".")
            }
        with self.work:
            u = engine.understand(rv, text, self.selected, self.url())
        if not self.model_url:
            self.model.last_used = time.time()
        return self._plan_out(
            u.result,
            u.seconds,
            u.notes,
            {"cmds": u.grounded, "selected": self.selected, "request": text},
        )

    # ------------------------------------------------------------ the Character tab
    def character(self, name: str | None, stats=False) -> dict:
        if not self.rv:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        with self.work:
            try:
                return {"view": charview.view(self.mgr, str(name or ""), stats is True)}
            except Refused as e:
                g = None if self._char_file(name) else self._gone_file(name)
                if g:  # never made here: only a Put back in its Backups writes it again
                    return {
                        "error": f"{g.stem} is no longer in the Save folder (deleted or renamed). BISburg kept "
                        "copies of it: open Backups to bring one back."
                    }
                return {"error": str(e)}

    def change(self, name: str | None, steps, stats=False) -> dict:
        """The tab's changes so far, tried on a copy: the plan "Do it" applies, and the copy to draw."""
        if not self.rv:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        checked = charview.check(steps)
        if isinstance(checked, str):
            return {"error": checked}
        name = str(name or "")
        with self.work:
            t0 = time.time()
            try:
                pl = rehearse.rehearse_steps(
                    self.mgr,
                    checked,
                    charview.describe,
                    lambda sb: charview.view(sb, name, stats is True),
                    keep=self.trial,
                )
            except Refused as e:
                return {"error": str(e)}
        if pl.failed is not None:
            return {"error": pl.asks[0].question, "failed": pl.failed}
        out = self._plan_out(pl, round(time.time() - t0, 2), [])
        out["view"] = pl.view
        return out

    def item(self, steps, owner, key, merc=False) -> dict:
        """What the tab's item editor can change on one item, as it is with the unsaved changes on it."""
        if not self.rv:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        checked = charview.check(steps or [])
        if isinstance(checked, str):
            return {"error": checked}
        if not (
            isinstance(owner, str)
            and isinstance(key, str)
            and 0 < len(owner) <= 60
            and 0 < len(key) <= 60
        ):
            return {"error": "which item?"}
        with self.work:
            try:
                return {
                    "item": rehearse.peek(
                        self.mgr,
                        checked,
                        lambda sb: charview.item_options(sb, owner, key, merc is True),
                        keep=self.trial,
                    )
                }
            except Refused as e:
                return {"error": str(e)}

    def find_in_saves(self, q, steps=None) -> dict:
        """Find in saves (the sidebar): items matching `q` on every character and in both shared stashes, as the
        Character tab shows them (its unsaved `steps`, on its kept copy). A player's short name finds the item it
        names ("soj", "cta", "wss"), a set or group name its pieces ("tal rasha", "organs"). Read-only, so it works
        while the game runs; each hit says where it is in words (`where`)."""
        rv = self.rv
        raw = " ".join(str(q or "").split())[:60]
        if rv is None or len(raw) < 2:
            return {"results": [], "total": 0}
        checked = charview.check(steps or [])
        if isinstance(checked, str):
            return {"error": checked}
        m = rv.cat.find(raw)
        named = (
            ([m.entry] if m.entry else m.choices[:6])
            if m.how in ("alias", "exact", "kind")
            else []
        )
        names = [
            n
            for n in dict.fromkeys(e.name for e in named + rv.cat.pieces(raw)[:12])
            if n.lower() != raw.lower()
        ]

        def _search(mgr: SaveManager) -> tuple[list[dict], int]:
            hits: list[dict] = []
            most = 0

            def run(query: str) -> int:
                nonlocal most
                try:
                    r = mgr.run("find", {"query": query[:60], "limit": 40})
                except Refused:
                    return 0
                hits.append(r["results"])
                most = max(most, r["total"])
                return len(r["results"])

            f = catalog.fold(raw)
            if (
                not run(raw) and f and f != raw.lower()
            ):  # the search reads "Trang-Oul's" as its own words
                run(f)
            for n in names:
                run(n)
            return hits, most

        with self.work:
            try:
                lists, most = (
                    rehearse.peek(self.mgr, checked, _search, keep=self.trial)
                    if checked
                    else _search(self.mgr)
                )
            except Refused as e:
                return {"error": str(e)}
        seen: set[tuple] = set()
        out: list[dict] = []
        for rs in lists:
            n: dict[tuple, int] = {}
            for r in rs:  # the same item matched by two names once; two like runes in one item stay two
                k = tuple(
                    r.get(x)
                    for x in (
                        "owner",
                        "container",
                        "tab",
                        "slot",
                        "x",
                        "y",
                        "code",
                        "socketed_in",
                        "key",
                    )
                )
                n[k] = n.get(k, 0) + 1
                if (k, n[k]) not in seen:
                    seen.add((k, n[k]))
                    out.append(dict(r, where=_find_where(r)))
        return {"results": out[:40], "total": max(len(out), most)}

    def _catalog_cache(
        self, rv: Resolver
    ) -> tuple[dict[int, int], dict[catalog.Entry, tuple[str, str]]]:
        """Each catalog entry's place in the catalog (by identity), and the (label, searched words) made so far
        for the item search: kept while the catalog is the same one."""
        cat = rv.cat
        if self._labels_of is not cat:
            self._index = {id(e): i for i, e in enumerate(cat.entries)}
            self._labels = {}
            self._labels_of = cat
        return self._index, self._labels

    def _creatable_entry(self, rv: Resolver, e: catalog.Entry) -> bool:
        """Whether the tab can make `e`. A plain item the game only makes magic (a ring, an amulet, a charm,
        a jewel), a quest item or a hidden twin base (non-droppable weapon/armor base sharing its name with a
        droppable one) is not offered; the Horadric Cube, the one quest item build_item makes, is."""
        if e.kind != "item":
            return True
        t = rv.t
        d = t.item(e.code) if e.code else None
        if (
            d is None
            or (d.quest and e.code.strip() != CUBE_CODE)
            or t.is_type(e.code, "char")
            or charview.hidden_twin(t, e.code)
        ):
            return False
        return not any(
            t.type_row.get(ty, {}).get("Magic", "").strip() == "1"
            for ty in (d.type, d.type2)
        )

    def _entry_text(self, rv: Resolver, e: catalog.Entry) -> tuple[str, str]:
        """The entry's label in the item search, and the folded words a search is matched against: its name,
        the base of a unique, set item or runeword, a set item's set, and for one of the rows the game keeps
        under one name every line that tells it apart ("cold die facet" is the Blizzard Rainbow Facet)."""
        _, cache = self._catalog_cache(rv)
        hit = cache.get(e)
        if hit is None:
            own: list[str] = []
            if e.kind in ("unique", "set"):
                rows = [
                    x
                    for x in rv.cat.by_name.get(catalog.fold(e.name), [])
                    if (x.kind, x.code) == (e.kind, e.code)
                ]
                own = (rv._variant_lines(rows).get(e.id) or []) if len(rows) > 1 else []
            label = e.label()
            if own and own[0]:
                what = "unique" if e.kind == "unique" else "set item"
                label = f"{e.name} [{own[0]}] ({what}{', ' + e.note if e.note else ''})"
            # the name, a unique's, set item's or runeword's base, its set and its own lines: not the label's
            # wrapper words ("unique", "set item", "item") or a plain item's kind, which every such entry has
            words = catalog.fold(
                " ".join([e.name, e.note if e.kind != "item" else "", e.group, *own])
            )
            hit = cache[e] = (label, words)
        return hit

    def _entry_label(self, rv: Resolver, e: catalog.Entry) -> str:
        """The entry as the item search lists it. A unique or set item the game keeps several rows of under one
        name (Rainbow Facet's eight, Arm of King Leoric's two) says what tells its row apart."""
        return self._entry_text(rv, e)[0]

    def find_items(self, q) -> dict:
        """The game's items `q` names: the item `q` is the whole name of, then a runeword paired with one base
        `q` names exactly ("spirit monarch"), then what else the chat takes `q` for (a short name, a kind of
        item), a set's or a group's pieces, then every item whose name, base, set or own lines have every word
        of `q` (uniques, set items, runewords, then plain ones); a misspelled name when nothing else fits. Items
        the tab cannot make (plain rings, amulets, charms, jewels, quest items but the Horadric Cube) are left
        out."""
        rv = self.rv
        if rv is None:
            return {"items": []}
        raw = " ".join(str(q or "").split())[:40]
        f = catalog.fold(raw)[:40]
        ws = f.split()
        if not ws or len(f) < 2:
            return {"items": []}
        cat = rv.cat
        index, _ = self._catalog_cache(rv)
        order = {"unique": 0, "set": 1, "runeword": 2, "item": 3}
        base_rows: list[dict] = []
        if len(ws) >= 2:
            seen_base: set[tuple[int, str]] = set()
            cands: list[tuple[int, str, int, str, str]] = []
            for cut in range(1, len(ws)):
                for rw_ws, base_ws in ((ws[:cut], ws[cut:]), (ws[cut:], ws[:cut])):
                    rm = cat.find(" ".join(rw_ws), ("runeword",))
                    if not (rm.ok and rm.how in ("exact", "alias")):
                        continue
                    bw = list(base_ws)
                    while bw and bw[0] in ("in", "a", "an", "the"):
                        bw.pop(0)
                    if not bw:
                        continue
                    # one exact base only: "armor", "sword" or "plate" names many, and then the runeword is
                    # made in its best base as before ("enigma armor" is still Enigma in the auto-chosen base)
                    bm = cat.base(" ".join(bw))
                    if not bm.ok or not bm.entry.code:
                        continue
                    rw, b = rm.entry, bm.entry
                    rw_i = index.get(id(rw))
                    if rw_i is None or (rw_i, b.code) in seen_base:
                        continue
                    made = [
                        x["id"]
                        for x in forge.options(
                            rv.t, "runeword", "", base=b.code, limit=500
                        )["results"]
                    ]
                    rid = next((i for i in rw.ids if i in made), None)
                    if rid is None:
                        continue
                    seen_base.add((rw_i, b.code))
                    cands.append((rw_i, rw.name, rid, b.code, b.name))
            if cands:
                with self.work:
                    for rw_i, rw_name, rid, code, base_name in cands:
                        if len(base_rows) >= 14:
                            break
                        try:
                            rv.mgr.run(
                                "forge_preview",
                                {
                                    "spec": {
                                        "quality": "runeword",
                                        "id": rid,
                                        "base": code,
                                    }
                                },
                            )
                        except Refused:
                            continue
                        label = f"{rw_name} ({base_name})"
                        base_rows.append(
                            {
                                "n": rw_i,
                                "kind": "runeword",
                                "label": label,
                                "base": code,
                            }
                        )
        seen: set[int] = set()
        out: list[tuple[int, catalog.Entry]] = []

        def add(es) -> None:
            for e in es:
                i = index.get(id(e))
                if i is not None and i not in seen and self._creatable_entry(rv, e):
                    seen.add(i)
                    out.append((i, e))

        m = cat.find(raw)
        named = [m.entry] if m.entry else list(m.choices)
        if m.how in ("alias", "exact", "kind", "words"):
            add(
                sorted(named, key=lambda e: (order.get(e.kind, 9), index.get(id(e), 0)))
            )
        # an item's whole name ("spirit ward" is a unique) stays above a runeword made in a base it names
        k = len(out) if m.how in ("alias", "exact") else 0
        add(cat.pieces(raw))
        hits = []
        for i, e in enumerate(cat.entries):
            n = self._entry_text(rv, e)[1]
            if all(w in n for w in ws):
                hits.append(
                    (
                        not catalog.fold(e.name).startswith(f),
                        order.get(e.kind, 9),
                        len(e.name),
                        i,
                        e,
                    )
                )
        hits.sort(key=lambda h: h[:4])
        add(h[4] for h in hits)
        # nothing else: a misspelling of one name ("shaco", "infinty"). Four letters are a letter off too many
        # names to guess at ("misc" is not Mist), and names that only look alike (m.near) are not offered.
        if not out and not base_rows and m.how == "close" and len(f) >= 5:
            add(named)
        rows = [
            {"n": i, "kind": e.kind, "label": self._entry_label(rv, e)} for i, e in out
        ]
        return {"items": (rows[:k] + base_rows + rows[k:])[:14]}

    def make(self, name, n, where, steps=None, base=None) -> dict:
        """The step that makes catalog entry `n` for `name` in `where`: a unique or set item, a runeword in
        `base` (when given) or in the best base the character can use (as the chat picks it), or a plain item.
        The character is read as the tab shows it, with its unsaved changes (`steps`): its class picks a random
        class-skills roll (Hellfire Torch) and the runeword's base, and its strength with its gear, plus the
        stat points it has to spend, which bases it can hold. The tab tries and shows the step."""
        rv = self.rv
        if rv is None:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        es = rv.cat.entries
        if (
            isinstance(n, bool)
            or not isinstance(n, int)
            or not 0 <= n < len(es)
            or not isinstance(where, str)
            or not charview._PLACES.match(where)
        ):
            return {"error": "which item, and where?"}
        if base is not None:
            d = (
                rv.t.items.get(base)
                if isinstance(base, str) and 1 <= len(base) <= 4
                else None
            )
            if (
                es[n].kind != "runeword"
                or d is None
                or d.kind not in ("weapon", "armor")
            ):
                return {"error": "which item, and where?"}
        checked = charview.check(steps or [])
        if isinstance(checked, str):
            return {"error": checked}

        def _build(mgr: SaveManager):
            crv = Resolver(
                mgr, rv.cat
            )  # the copy's resolver, with the catalog already read
            s = mgr.run("show", {"name": str(name or ""), "section": "stats"})
            cls = s["summary"]["class"]
            st = s.get("stats") or {}
            try:
                sh = mgr.run("sheet", {"name": s["summary"]["name"]})
                eff_str = ((sh.get("attributes") or {}).get("strength") or {}).get(
                    "value"
                )
            except Exception:  # noqa: BLE001 - the strength with gear is a refinement; a sheet that fails falls back to the base stat
                eff_str = None
            if not isinstance(eff_str, int):
                eff_str = st.get("strength")
            reach = (
                (eff_str + int(st.get("statpts") or 0))
                if isinstance(eff_str, int)
                else None
            )
            made = crv._spec(es[n], {}, cls, eff_str, reach=reach, base_code=base)
            if isinstance(made, Ask):
                return made
            kind, what, label = made
            if kind == "forge":
                dressed = crv._dress(what, {}, label, cls)
                if isinstance(dressed, Ask):
                    return dressed
                what, _ = dressed
            return s, kind, what, label

        with self.work:
            try:
                r = (
                    rehearse.peek(self.mgr, checked, _build, keep=self.trial)
                    if checked
                    else _build(self.mgr)
                )
            except Refused as e:
                return {"error": str(e)}
        if isinstance(r, Ask):
            return {"error": r.question}
        s, kind, what, label = r
        owner = (
            (HC_SHARED if s["summary"].get("hardcore") else "shared")
            if where.startswith("shared:")
            else s["summary"]["name"]
        )
        step = (
            {"op": "forge_item", "args": {"owner": owner, "spec": what, "where": where}}
            if kind == "forge"
            else {
                "op": "item_add",
                "args": {"owner": owner, "code": what, "where": where},
            }
        )
        return {"steps": [step], "label": label}

    def minmax(self, name, mode, weapon_set=None, steps=None) -> dict:
        """One press on the Character tab, without the model: the minmax_apply step for `name` as the tab shows it
        (its unsaved `steps`), which the tab tries as its own Step back. "perfect": every variable roll of the worn
        items (both weapon sets), the inventory charms and the hired mercenary's worn items at its best, nothing
        else, so it needs no skills. "minmax": minmax_plan for mapping (bases, perfect rolls, corruptions, sockets),
        built around the main skill, on `weapon_set` (1 or 2: the set the tab shows; None: the one in use)."""
        if not self.rv:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        if (
            mode not in ("perfect", "minmax")
            or isinstance(weapon_set, bool)
            or weapon_set not in (None, 1, 2)
        ):
            return {"error": "Perfect rolls or Min-max gear?"}
        checked = charview.check(steps or [])
        if isinstance(checked, str):
            return {"error": checked}

        def _plan(mgr: SaveManager) -> dict:
            if mode == "perfect":
                who, planned, seen = _perfect_steps(mgr, str(name or ""))
                if not seen:
                    return {
                        "noop": "Nothing worn, in inventory charms, or on the mercenary has rolls to perfect."
                    }
                if not planned:
                    return {
                        "noop": "Every variable roll on worn items, weapon swap, inventory charms and mercenary "
                        "gear is already perfect (or better)."
                    }
            else:
                try:
                    plan = mgr.run(
                        "minmax_plan",
                        {
                            "name": str(name or ""),
                            "merc": True,
                            "goal": "mapping",
                            **(
                                {"weapon_set": weapon_set}
                                if weapon_set in (1, 2)
                                else {}
                            ),
                        },
                    )
                except Refused as e:
                    if "no skills to build around" not in str(e):
                        raise
                    return {
                        "error": "Put points into your main skill on the Skills card below first so Min-max "
                        "gear knows what build to optimize for (Perfect rolls works without skills)."
                    }
                who, planned = plan["name"], plan["apply"]["args"]["steps"]
                if not planned:
                    return {
                        "noop": "Worn gear, charms and mercenary items are already as good as the min-max "
                        "planner can make them."
                    }
            return {
                "step": {"op": "minmax_apply", "args": {"name": who, "steps": planned}}
            }

        with self.work:
            try:
                return (
                    rehearse.peek(self.mgr, checked, _plan, keep=self.trial)
                    if checked
                    else _plan(self.mgr)
                )
            except Refused as e:
                return {"error": str(e)}

    def build_bases(self, q, quality) -> dict:
        """Bases for a magic, rare or crafted item with chosen affixes (the tab's builder)."""
        if not self.rv:
            return {"bases": []}
        text = " ".join(str(q or "").split())[:40]
        if len(text) < 2:
            return {"bases": []}
        with self.work:
            try:
                return {
                    "bases": charview.build_bases(self.mgr, text, str(quality or ""))
                }
            except Refused as e:
                return {"error": str(e)}

    def build_options(self, quality, base, recipe, ilvl) -> dict:
        """What the builder offers for one base: affixes, counts by item level, names, recipes, automagic."""
        if not self.rv:
            return {
                "error": self.problem
                or "Still reading the game's tables, try again in a moment."
            }
        with self.work:
            try:
                return {
                    "build": charview.build_options(
                        self.mgr, str(quality or ""), base, recipe, ilvl
                    )
                }
            except Refused as e:
                return {"error": str(e)}

    def images(self, names) -> dict:
        """Item pictures from the install (base64 PNG by name); none when there is no install to read."""
        if not self.mgr:
            return {"images": {}, "missing": []}
        with self.pics:
            try:
                return self.mgr.run("item_images", {"names": names})
            except Refused as e:
                return {"images": {}, "missing": [], "note": str(e)}

    def skill_icons(self, cls) -> dict:
        if not self.mgr:
            return {"icons": {}}
        with self.pics:
            try:
                return self.mgr.run("skill_icons", {"class_name": cls})
            except Refused as e:
                return {"icons": {}, "note": str(e)}

    def _plan_out(
        self, pl, seconds: float, notes: list, replay: dict | None = None
    ) -> dict:
        """`replay` (chat plans): the grounded commands and who was selected, so a plan the game outdated by saving
        is worked out again on the new files without asking the model again."""
        pid = uuid.uuid4().hex[:12]
        if pl.steps:  # only the newest plan can be applied
            self.plans = {
                pid: {
                    "steps": pl.steps,
                    "stamp": pl.stamp,
                    "created": pl.created,
                    "time": time.time(),
                    "replay": replay,
                }
            }
        return {
            "id": pid if pl.steps else None,
            "lines": [s.line for s in pl.steps],
            "asks": [
                {
                    "question": a.question,
                    "choices": a.choices,
                    "picks": getattr(a, "picks", []),
                }
                for a in pl.asks
            ],
            "details": pl.details,
            "created": pl.created,
            "seconds": seconds,
            "notes": notes,
            "info": getattr(pl, "info", []),
        }

    def apply(self, pid: str) -> dict:
        if (
            str(pid) in self.plans
        ):  # keep the plan: it is pressed again once the new tables are read
            why = self._not_now()
            if why:
                return {"done": [], "error": why}
        if (
            str(pid) in self.plans and self.mgr.game_running()
        ):  # keep the plan: it is pressed again once the game is closed
            return {
                "done": [],
                "game_running": True,
                "error": "Diablo II is running: close it, then press Do it again. Nothing was written.",
            }
        p = self.plans.pop(str(pid), None)
        if not p:
            return {"error": "That change is no longer waiting. Ask again."}
        done, first_backup = [], {}
        with (
            self.work,
            self._press(),
        ):  # every step's backup in one group: one row, one Put back
            now = rehearse.stamp(self.mgr.save_dir, set(p.get("stamp", {})))
            moved = [
                n
                for n, st in p.get("stamp", {}).items()
                if (st is None and n in now)
                or (st is not None and now.get(n) != tuple(st))
            ]
            if moved:  # the game saved since: work the plan out again on what it saved, write nothing
                return self._stale(p, moved)
            for s in p["steps"]:
                try:
                    random.seed(s.seed)  # None: from the system, as ever
                    r = self.mgr.run(s.op, s.args)
                except GameRunning:
                    if (
                        not done
                    ):  # the game started just now: nothing written, the plan waits
                        self.plans[str(pid)] = p
                        return {
                            "done": [],
                            "game_running": True,
                            "error": "Diablo II is running: close it, then press Do it again. Nothing was written.",
                        }
                    self._remember(first_backup, done, p.get("created", []))
                    return {
                        "done": done,
                        "error": f'Stopped at "{s.line}": Diablo II was started. '
                        "Close it; Undo puts back what was saved.",
                        **_unsaved(s),
                    }
                except (
                    PartlyWritten
                ) as e:  # the step failed and some of its files could not be put back
                    for (
                        f
                    ) in e.files:  # Undo puts them back as they were before this press
                        first_backup.setdefault(f, e.backup)
                    saved = (
                        "Already saved: " + "; ".join(f'"{d}"' for d in done) + ". "
                        if done
                        else ""
                    )
                    done.append(s.line + " (partly saved)")
                    self._note_writes(
                        [({"backup": e.backup, "files": e.files}, done[-1])]
                    )
                    self._remember(first_backup, done, p.get("created", []))
                    targets = set(p.get("stamp", {})) | set(e.files)
                    why = (
                        self._write_reason(e.cause, targets)
                        if isinstance(e.cause, OSError)
                        else str(e.cause)
                    )
                    return {
                        "done": done,
                        "error": f'Stopped at "{s.line}": {why}. {saved}'
                        f"{_cap(_and([_file_words(f) for f in e.files]))} kept this change "
                        "and the rest did not. Press Undo (or Put back in Backups) once the "
                        "file is free.",
                        **_unsaved(s),
                    }
                except Refused as e:
                    self._remember(first_backup, done, p.get("created", []))
                    return {
                        "done": done,
                        "error": f'Stopped at "{s.line}": {e}',
                        **_unsaved(s),
                    }
                except (
                    OSError
                ) as e:  # Windows: locked, read-only, protected folder, or disk full
                    # the failed step was rolled back itself (when it could not be, _commit raised PartlyWritten)
                    why = self._write_reason(e, set(p.get("stamp", {})))
                    if not done:  # nothing written: the plan waits so the player can fix access and press Do it again
                        self.plans[str(pid)] = p
                        return {
                            "done": [],
                            "retry": True,
                            "error": f'Stopped at "{s.line}": {why}. Nothing was written.',
                        }
                    self._remember(first_backup, done, p.get("created", []))
                    saved = (
                        "Already saved: "
                        + "; ".join(f'"{d}"' for d in done)
                        + ". Undo puts those back."
                    )
                    return {
                        "done": done,
                        "error": f'Stopped at "{s.line}": {why}. {saved}',
                        **_unsaved(s),
                    }
                except Exception as e:  # a bug: keep Undo for what was saved, and leave the traceback for a report
                    self._remember(first_backup, done, p.get("created", []))
                    log = error_log(self.data, f'applying the step "{s.op}"')
                    saved = (
                        "Already saved: "
                        + "; ".join(f'"{d}"' for d in done)
                        + ". Undo puts those back."
                        if done
                        else "Nothing was written."
                    )
                    return {
                        "done": done,
                        "error": f'Stopped at "{s.line}": BISburg hit a bug '
                        f"({type(e).__name__}: {e}). {saved} {_bug_where(log)}",
                        **_unsaved(s),
                    }
                finally:
                    random.seed()
                for f in r.get("files", []):
                    first_backup.setdefault(f, r.get("backup"))
                self._note_writes([(r, s.line)])
                done.append(s.line)
        self._remember(first_backup, done, p.get("created", []))
        out = {"done": done}
        if p.get("created"):
            self.selected = p["created"][-1]
            self.save_cfg(selected=self.selected)
            out["select"] = self.selected
        return out

    @contextlib.contextmanager
    def _press(self):
        """One press of Do it, Undo or Put back, called holding self.work: every backup its writes keep shares one
        group, so the Backups list shows the press as one row and Put back returns every file it wrote. The group
        is cleared however the press ends (refused, the game started, a locked file, a bug)."""
        mgr = self.mgr
        if mgr:
            mgr.group = uuid.uuid4().hex[:12]
        try:
            yield
        finally:
            if mgr:
                mgr.group = None

    def _stale(self, p: dict, moved: list) -> dict:
        """Called holding self.work. The Character tab works its own unsaved edits out again (it keeps them); a chat
        plan's commands are tried again here on the files as they are now, and the new plan comes back to be checked."""
        who = ", ".join(
            sorted(
                "the shared stash" if n.endswith(".stash") else n[:-4] for n in moved
            )
        )
        said = (
            f"Diablo II saved {who} since this plan was worked out. Nothing was written"
        )
        out = {"done": [], "stale": True, "error": said + "."}
        r = p.get("replay")
        rv = self.rv
        if (
            not r or not r.get("cmds") or rv is None
        ):  # no tables to work it out with: it is asked again
            return out
        t0 = time.time()
        pl = rehearse.rehearse(rv, r["cmds"], r.get("selected"), r.get("request", ""))
        out["plan"] = self._plan_out(pl, round(time.time() - t0, 2), [], r)
        out["plan"]["note"] = (
            said
            + "; here is your change worked out again on what the game saved. "
            + (
                "Check it and press Do it once more."
                if pl.steps
                else "It no longer fits:"
            )
        )
        return out

    def _remember(self, first_backup: dict, done: list, created: list) -> None:
        if not done:
            return
        restore, by_file = [], {}
        for f, b in first_backup.items():
            if not b:
                continue
            name = "shared" if f.endswith(".stash") else f[:-4]
            if name not in created:
                restore.append((name, b))
                by_file[f] = b  # Undo puts every one of these back in one write
        # the files as this change left them: Undo tells when the game has written them since (play would be lost)
        stamp = rehearse.stamp(self.mgr.save_dir, set(by_file))
        self.last = {
            "restore": restore,
            "by_file": by_file,
            "lines": done,
            "created": list(created),
            "stamp": stamp,
            "files": sorted(by_file),
        }

    def undo(self, force: bool = False) -> dict:
        last = self.last
        if not last:
            return {"error": "Nothing to undo."}
        why = self._not_now()
        if why:  # Undo stays for when the new tables are read
            return {"error": why}
        if (
            self.mgr.game_running()
        ):  # keep what Undo would put back until the game is closed
            return {
                "game_running": True,
                "error": "Diablo II is running: close it, then press Undo again. Nothing was put back.",
            }
        if not force and "stamp" in last:
            now = rehearse.stamp(self.mgr.save_dir, set(last.get("files", [])))
            moved = sorted(
                {
                    _file_words(n)
                    for n in set(now) | set(last["stamp"])
                    if now.get(n) != last["stamp"].get(n)
                }
            )
            if moved:
                return {
                    "warn": (
                        f"{', '.join(moved)} changed since this change was saved (did you play?). "
                        "Undo puts back the files from before the change, so that play would be lost too."
                    ),
                    "lines": last["lines"],
                }

        def nm(f: str) -> str:
            return "shared" if f.endswith(".stash") else f[:-4]

        def kept(error: str) -> dict:  # nothing went back and Undo stays
            if (
                not force and "stamp" in last
            ):  # checked just above: a write put back as it was is not play
                self.last = {
                    **last,
                    "stamp": rehearse.stamp(
                        self.mgr.save_dir, set(last.get("files", []))
                    ),
                }
            return {"error": error}

        by_file = last.get("by_file")
        if by_file is None:  # never: every Undo since _remember keeps it
            by_file = {
                f: b
                for n, b in last["restore"]
                for f in last.get("files", [])
                if nm(f) == n
            }
        lines = "; ".join(last["lines"])
        r = {
            "files": [],
            "skipped": [],
            "no_copy": [],
        }  # a press that only made characters: nothing to put back
        with self.work, self._press():
            if by_file:  # every file of the change in one write: all of it goes back, or none of it
                first = next(iter(by_file))
                try:
                    r = self.mgr.run(
                        "restore",
                        {"name": nm(first), "backup": by_file[first], "files": by_file},
                    )
                except GameRunning:
                    return {
                        "game_running": True,
                        "error": "Diablo II is running: close it, then press Undo again. Nothing was put back.",
                    }
                except PartlyWritten as e:  # e.files already hold what Undo put back; the rest still hold the change
                    self._note_writes(
                        [
                            (
                                {"backup": e.backup, "files": e.files},
                                "Undo (partly): " + lines,
                            )
                        ]
                    )
                    back = {f.lower() for f in e.files}
                    rest = {f: b for f, b in by_file.items() if f.lower() not in back}
                    self.last = (
                        None
                        if not rest
                        else {
                            **last,
                            "by_file": rest,
                            "restore": [(nm(f), b) for f, b in rest.items()],
                            "files": sorted(rest),
                            "stamp": rehearse.stamp(self.mgr.save_dir, set(rest)),
                        }
                    )
                    why = (
                        self._write_reason(e.cause, set(by_file))
                        if isinstance(e.cause, OSError)
                        else str(e.cause).rstrip(".")
                    )
                    said = f"Undo stopped part-way: {why}. Put back: {_and([_file_words(f) for f in e.files])}."
                    if rest:
                        still = _cap(_and([_file_words(f) for f in rest]))
                        said += (
                            f" {still} still hold{'s' if len(rest) == 1 else ''} the change. "
                            "Press Undo again once the file is free."
                        )
                    return {"error": said}
                except Refused as e:
                    if str(e).startswith(
                        NOTHING_BACK
                    ):  # only files the change made, or gone since: never can go back
                        self.last = None
                        return {
                            "error": f"Nothing was put back: {str(e)[len(NOTHING_BACK) :]}. Undo has nothing it "
                            "can put back, so it is cleared."
                        }
                    return kept(f"Nothing was put back: {e}")
                except OSError as e:  # locked by another program or the disk full: _commit put every file back
                    return kept(
                        f"Nothing was put back: {self._write_reason(e, set(by_file))}. Press Undo again once the file is free."
                    )
                except (
                    Exception
                ) as e:  # a bug: nothing is back (_commit rolled back), so Undo stays
                    log = error_log(self.data, "undoing")
                    return kept(
                        f"BISburg hit a bug ({type(e).__name__}: {e}). Nothing was put back. {_bug_where(log)}"
                    )
            self.last = None
            if r["files"]:
                self._note_writes([(r, "Undo: " + lines)])
        res = {
            "undone": last["lines"],
            "files": list(dict.fromkeys(nm(f) for f in r["files"])),
        }
        notes = []
        if last.get("created"):
            notes.append(
                f"New characters are not removed by Undo ({', '.join(last['created'])}): delete them on "
                "the game's character screen if you don't want them."
            )
        left = [f"{s} (it is no longer in the Save folder)" for s in r["skipped"]]
        left += [
            f"{_file_words(f)} (this change made it; there was no earlier copy)"
            for f in r["no_copy"]
        ]
        if left:
            notes.append("Left as it is: " + "; ".join(left) + ".")
        if notes:
            res["note"] = " ".join(notes)
        return res

    # ------------------------------------------------------------ backups of one character, kept across restarts
    _OP_WORDS = {
        "set_level": "Level changed",
        "set_stats": "Stats changed",
        "set_skills": "Skills changed",
        "respec": "Points given back",
        "revive_character": "Revived",
        "set_hardcore": "Mode changed",
        "corpse_take": "Corpse items taken back",
        "set_gold": "Gold changed",
        "set_quests": "Quests changed",
        "set_waypoints": "Waypoints changed",
        "stash_counters": "Stash counters changed",
        "set_progress": "Progress changed",
        "item_add": "Item added",
        "item_remove": "Item removed",
        "item_move": "Item moved",
        "item_copy": "Item copied",
        "clone": "Character copied",
        "take_file_name": "Character named after its file",
        "items_move_all": "Items moved",
        "items_remove_all": "Items removed",
        "restore": "An earlier copy put back",
        "fix_socketed_gems": "Socketed gems tidied",
        "minmax_apply": "Gear min-maxed",
        "stash_take": "Taken from stash counter",
        "stash_put": "Moved to stash counter",
    }

    def _changes_path(self) -> Path:
        """changes.json of the Save folder open now, beside (never inside) its backups folder: data/changes.json for
        data/backups, data/changes-<hash>.json for data/backups-<hash>."""
        b = self.mgr.backup_dir.name if self.mgr else ""
        return self.data / (
            f"changes-{b[8:]}.json" if b.startswith("backups-") else "changes.json"
        )

    def _log(self) -> dict:
        """changes.json in the app's data folder: a plain label per backup id (the line the player saw), and
        the hash of each save file as BISburg last wrote it (so a restore can tell when the game wrote it since)."""
        try:
            d = json.loads(self._changes_path().read_text())
        except (OSError, ValueError):
            d = {}
        return {
            "labels": dict(d.get("labels") or {}),
            "written": dict(d.get("written") or {}),
        }

    def _note_writes(self, results: list) -> None:
        if not results or not self.mgr:
            return
        self.save_problem = ""
        log = self._log()
        for r, label in results:
            if r.get("backup"):
                log["labels"][r["backup"]] = label
            for f in r.get("files", []):
                p = self.mgr.save_dir / f
                if p.exists():
                    log["written"][f] = hashlib.sha256(p.read_bytes()).hexdigest()
        log["labels"] = dict(sorted(log["labels"].items())[-1000:])
        dest = self._changes_path()
        tmp = self.data / f".{dest.name}.tmp"
        try:
            tmp.write_text(json.dumps(log, indent=1))
            os.replace(tmp, dest)
        except OSError:
            pass  # the labels are a nicety: a write that failed is still made and backed up

    def _char_file(self, name) -> Path | None:
        name = str(name or "")
        for f in self.mgr.save_dir.glob("*.d2s"):
            if f.stem.lower() == name.lower():
                return f
        return None

    def _gone_file(self, name) -> Path | None:
        """Where a character no longer in the Save folder would go back (its name as its newest copy spells it),
        when BISburg kept copies of it; else None."""
        name = str(name or "")
        try:
            validate_name(name)
        except ValueError:
            return None
        want = f"{name}.d2s".lower()
        if not self.mgr.has_backups(want):
            return None
        for b in self.mgr.run("backups", {"name": name})["backups"]:
            for fn in b["files"]:
                if fn.lower() == want:
                    return self.mgr.save_dir / fn
        return None

    def _label(self, bid: str, log: dict) -> str:
        if bid in log["labels"]:
            return log["labels"][bid]
        m = self.mgr.backup_meta(bid)
        if not m:
            return "A change"
        op = m.get("op") if isinstance(m.get("op"), str) else ""
        a = m.get("args") if isinstance(m.get("args"), dict) else {}
        if op == "set_level" and "level" in a:
            return f"Level set to {a['level']}"
        return self._OP_WORDS.get(op) or (
            op.replace("_", " ").capitalize() or "A change"
        )

    def backups(self, name, stash: bool = False) -> dict:
        """The backups of a character's file, or with `stash` of the shared stash of its mode, newest first. Each
        row tells which other save files that backup holds ("also": they go back with it) and whether it is "same"
        as the files are now. The backups one press of Do it made (a group) are one row: the copy from before the
        press, with "more" for its other steps, and "also" and "same" over every file that press wrote."""
        if not self.mgr:
            return {"error": self.problem or "No Save folder yet."}
        with self.work:
            c, f, err = self._bk_target(name, stash)
            if err:
                return {"error": err}
            try:
                rows = self.mgr.run("backups", {"name": f.stem})["backups"]
            except Refused as e:
                return {"error": str(e)}
            log, shas, out, here = self._log(), {}, [], f.exists()
            members = self.mgr.group_backups(
                {b["group"] for b in rows if b.get("group")}
            )
            for press in self._fold(rows):
                b, g = (
                    press[-1],
                    press[-1].get("group"),
                )  # the oldest row: the copy from before the press
                files = (
                    self._press_files(members[g]) if g else self._backup_files(b["id"])
                )
                others = self._others(files, f)
                row = {
                    "id": b["id"],
                    "time": b.get("time"),
                    "label": self._label(b["id"], log),
                    "same": here and self._same(files, shas),
                    "also": [
                        _file_words(x)
                        for x in others
                        if self._save_file(x) or x in STASH_FILES
                    ],
                    "gone": [
                        Path(x).stem
                        for x in others
                        if not self._save_file(x) and x not in STASH_FILES
                    ],
                }
                if g:
                    row.update(more=len(press) - 1, group=g)
                out.append(row)
            played = self._played(f, rows, log)
        res = {
            "name": (c or f).stem,
            "file": _file_words(f.name),
            "backups": out,
            "played": played,
        }
        if not here:  # no longer in the Save folder: Put back brings this one file back
            res["gone"] = True
        return res

    def _bk_target(self, name, stash: bool) -> tuple:
        """(character file, the file its backups list is of, error): the character's .d2s, or with `stash` the shared
        stash of its mode (the hardcore one for a hardcore character)."""
        c = self._char_file(name)
        if not c:
            g = (
                None if stash else self._gone_file(name)
            )  # deleted or renamed since: its copies can bring it back
            if g:
                return None, g, None
            return None, None, f"No character named {name!r} in the Save folder."
        if not stash:
            return c, c, None
        try:
            hc = self.mgr.load_char(c.stem)[1].hardcore
        except (Refused, OSError) as e:
            return c, None, str(e)
        f = self.mgr.save_dir / (HC_STASH_FILE if hc else STASH_FILE)
        if not f.exists() and not self.mgr.has_backups(f.name):
            return c, None, f"No {_file_words(f.name)} in the Save folder."
        return c, f, None

    def _backup_files(self, bid: str) -> dict:
        """{file name: sha256} of every save file a backup holds."""
        return dict((self.mgr.backup_meta(bid) or {}).get("files") or {})

    def _press_files(self, ids: list) -> dict:
        """{file name: sha256} of every save file the backups of one press (`ids`, oldest first) hold, each as its
        oldest copy there: the file as it was just before the press."""
        files: dict = {}
        for bid in ids:
            for fn, sha in self._backup_files(bid).items():
                files.setdefault(fn, sha)
        return files

    @staticmethod
    def _fold(rows: list) -> list:
        """Backups rows (newest first) as presses: neighbouring rows of one group together (a press runs holding
        self.work, so nothing comes between them), a row without a group alone."""
        out: list = []
        for b in rows:
            g = b.get("group")
            if g and out and out[-1][0].get("group") == g:
                out[-1].append(b)
            else:
                out.append([b])
        return out

    def _save_file(self, fname: str) -> Path | None:
        """The Save folder's file a backup's file name stands for (a character's in any case), None when not there."""
        if fname in STASH_FILES:
            p = self.mgr.save_dir / fname
            return p if p.exists() else None
        return (
            self._char_file(Path(fname).stem)
            if fname.lower().endswith(".d2s")
            else None
        )

    @staticmethod
    def _others(files: dict, f: Path) -> list:
        """A backup's save files other than `f`: characters by name, then the shared stashes."""
        return sorted(
            (x for x in files if x.lower() != f.name.lower()),
            key=lambda x: (x in STASH_FILES, x.lower()),
        )

    def _same(self, files: dict, shas: dict) -> bool:
        """True when every file of a backup that is still in the Save folder is as that backup holds it."""
        seen = False
        for fn, sha in files.items():
            p = self._save_file(fn)
            if not p:
                continue
            if p.name not in shas:
                shas[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
            if shas[p.name] != sha:
                return False
            seen = True
        return seen

    def _played(self, f: Path, rows: list | None, log: dict) -> bool:
        """True when the file is not as BISburg last wrote it: the game (or something else) wrote it since.
        `rows`: that file's backups (read here when None), for a file written before changes.json was kept."""
        if not f.is_file():  # no longer in the Save folder: nothing in it to lose
            return False
        w = log["written"].get(f.name)
        if w:
            return hashlib.sha256(f.read_bytes()).hexdigest() != w
        if rows is None:
            rows = self.mgr.run("backups", {"name": f.stem})["backups"]
        newest = max(
            (b.get("time") or 0 for b in rows), default=0
        )  # written before this log was kept
        return bool(newest) and f.stat().st_mtime > newest + 5

    def _restore_warn(
        self,
        f: Path,
        rows: list,
        log: dict,
        backup: str,
        others: list,
        label: str,
        group: str | None = None,
        newest: str | None = None,
    ) -> str | None:
        """Why putting this backup back may cost something, or None: a file about to be written that the game saved
        since BISburg did, another file of the backup that BISburg changed again since, a character no longer here.
        For a press (`group`, its newest backup `newest`) only changes after the whole press count, never its own
        later steps."""
        who = _cap(_file_words(f.name))
        if not others:  # only this file: as before
            if not self._played(f, rows, log):
                return None
            return (
                f"{who} changed since BISburg last saved it (did you play?). Putting back this copy loses that "
                "play too. A copy of the file as it is now is kept first, so Undo can bring it back."
            )
        played = [_file_words(f.name)] if self._played(f, rows, log) else []
        put, newer, gone = [], [], []
        for x in others:
            p = self._save_file(x)
            if (
                not p and x not in STASH_FILES
            ):  # a character deleted since: not recreated
                gone.append(Path(x).stem)
                continue
            put.append(_file_words(x))
            xrows = self.mgr.run("backups", {"name": Path(x).stem})["backups"]
            if p and self._played(p, xrows, log):
                played.append(_file_words(x))
            later = self._fold(
                [
                    b
                    for b in xrows
                    if b["id"] > (newest or backup)  # ids sort by time; newest first
                    and not (group and b.get("group") == group)
                ]
            )
            if later:
                times = "once" if len(later) == 1 else f"{len(later)} times"
                newer.append(
                    f'{_file_words(x)} was changed {times} by BISburg since this copy (newest: "'
                    f'{self._label(later[0][-1]["id"], log)}"): putting it back undoes those changes to it too.'
                )
        if not (played or newer or gone):
            return None
        out = []
        if put:
            out.append(
                f'{who} and {_and(put)} are put back together as they were before "{label}": that '
                f"change wrote {'both' if len(put) == 1 else 'them all'}, so an item it moved is neither lost "
                "nor doubled."
            )
        if played:
            out.append(
                f"{_cap(_and(played))} changed since BISburg last saved {'it' if len(played) == 1 else 'them'} "
                "(did you play?): putting back this copy loses that play too."
            )
        out += [_cap(n) for n in newer]
        if gone:
            one = len(gone) == 1
            out.append(
                f"{_and(gone)} {'is' if one else 'are'} no longer in the Save folder, so "
                f"{'is' if one else 'are'} not put back: an item that change moved to or from "
                f"{'that character' if one else 'them'} is not made whole."
            )
        out.append(
            "A copy of the files as they are now is kept first, so Undo can bring them back."
        )
        return " ".join(out)

    def restore(self, name, backup, force: bool = False, stash: bool = False) -> dict:
        """Put back a copy from a character's Backups list (or with `stash` from its shared stash's). When the change
        that copy was kept before also wrote other save files, they all go back together, so an item it moved
        between them is neither lost nor doubled; Undo puts all of them back again. A file no longer in the Save folder
        (a deleted character, a shared stash) comes back alone, from the copy picked: never with the other files."""
        if not self.mgr:
            return {"error": self.problem or "No Save folder yet."}
        why = self._not_now()
        if why:
            return {"error": why}
        with self.work:  # the backups are read as no write is making one
            known = self._char_file(name) or self._gone_file(name)
        if not isinstance(backup, str) or not known:
            return {"error": "Which character, and which copy?"}
        if self.mgr.game_running():
            return {
                "game_running": True,
                "error": "Diablo II is running: close it, then press Put back again. Nothing was put back.",
            }
        with self.work, self._press():  # the Put back's own backup is one press too
            _, f, err = self._bk_target(name, stash)
            if err:
                return {"error": err}
            try:
                rows = self.mgr.run("backups", {"name": f.stem})["backups"]
            except Refused as e:
                return {"error": str(e)}
            row = next((b for b in rows if b["id"] == backup), None)
            if not row:
                return {"error": "That copy is no longer in the backups."}
            log, g, more, ids = self._log(), row.get("group"), 0, []
            if g:  # one press of Do it: every file it wrote goes back as it was before the press
                press = [b for b in rows if b.get("group") == g]
                row, more = press[-1], len(press) - 1
                ids = self.mgr.group_backups({g})[g]
            label = self._label(row["id"], log)
            others = self._others(
                self._press_files(ids) if g else self._backup_files(backup), f
            )
            back = (
                not f.exists()
            )  # no longer in the Save folder: this one file comes back, the others stay
            who = _cap(_file_words(f.name))
            if (
                back and g
            ):  # the press's oldest copy of it: the file as it was just before the press
                backup = next(
                    (
                        b
                        for b in ids
                        if f.name.lower() in {x.lower() for x in self._backup_files(b)}
                    ),
                    row["id"],
                )
            if not force:
                if back:
                    warn = (
                        (
                            f'{who} alone is brought back as it was before "{label}". That change also wrote '
                            f"{_and([_file_words(x) for x in others])}; those stay as they are now, so an item it "
                            "moved between them may be in both."
                        )
                        if others
                        else None
                    )
                else:
                    try:
                        warn = self._restore_warn(
                            f,
                            rows,
                            log,
                            backup,
                            others,
                            label,
                            g,
                            max(ids, default=None),
                        )
                    except Refused as e:
                        return {"error": str(e)}
                if warn:
                    return {"warn": warn}
            when = time.strftime("%H:%M", time.localtime(row.get("time") or 0))
            line = f'{who} {"brought" if back else "put"} back as it was before "{label}" ({when})'
            if more and not back:
                line += (
                    f" and {more} more change{'' if more == 1 else 's'} saved with it"
                )
            args = {
                "name": "shared" if f.name in STASH_FILES else f.stem,
                "backup": backup,
            }
            if back:  # that one file from that copy; a stash alone, never the other mode's, which is still here
                if f.name in STASH_FILES:
                    args["files"] = {f.name: backup}
            elif g:
                args["group"] = (
                    g  # every file that press wrote, each from its oldest copy, in one write
                )
            elif others:
                args["whole"] = True  # every file that change wrote, in one write
            targets = {f.name} if back else {f.name, *others}
            try:
                r = self.mgr.run("restore", args)  # makes its own backup first
            except (
                PartlyWritten
            ) as e:  # some files went back and could not be returned as they were
                why = (
                    self._write_reason(e.cause, targets)
                    if isinstance(e.cause, OSError)
                    else str(e.cause)
                )
                words = _and([_file_words(x) for x in e.files])
                self._note_writes(
                    [({"backup": e.backup, "files": e.files}, line + " (partly)")]
                )
                self._remember(
                    {x: e.backup for x in e.files}, [line + " (partly)"], []
                )  # Undo returns them too
                return {
                    "error": f"Only part was put back: {why}. {_cap(words)} went back to the earlier copy; the "
                    "other files of this change still hold what they held before Put back. Press Put back "
                    "again once the file is free, or Undo to leave everything as it was before Put back."
                }
            except (Refused, GameRunning) as e:
                return {"error": f"Nothing was put back: {e}"}
            except OSError as e:  # locked or the disk full: _commit rolled back
                return {
                    "error": f"Nothing was put back: {self._write_reason(e, targets)}."
                }
            also = [
                _file_words(x)
                for x in self._others(dict.fromkeys(r.get("files", [])), f)
            ]
            if also:
                line += f", together with {_and(also)}"
            self._note_writes([(r, line)])
            # Undo then finds no earlier copy of a brought-back file and leaves it: nothing here ever deletes a file
            self._remember({x: r.get("backup") for x in r.get("files", [])}, [line], [])
        if back:
            return {
                "done": line
                + ". Changes saved after that copy and play since are not in it",
                "files": r.get("files", []),
                "brought": True,
            }
        return {"done": line, "files": r.get("files", [])}

    def take_file_name(self, file) -> dict:
        """A save whose file was renamed in Windows: write the file's name into it, so the game and BISburg open it."""
        if not self.mgr:
            return {"error": self.problem or "No Save folder yet."}
        why = self._not_now()
        if why:
            return {"error": why}
        if not isinstance(file, str) or not any(
            f.name == file for f in self.mgr.save_dir.glob("*.d2s")
        ):
            return {"error": "Which save?"}
        if self.mgr.game_running():
            return {
                "game_running": True,
                "error": "Diablo II is running: close it, then press Name it again. Nothing was written.",
            }
        with self.work, self._press():
            try:
                r = self.mgr.run("take_file_name", {"file": file})
            except (
                PartlyWritten
            ) as e:  # the write failed and the file could not be put back as it was
                why = (
                    self._write_reason(e.cause, {file})
                    if isinstance(e.cause, OSError)
                    else str(e.cause)
                )
                return {
                    "error": f"{file} could not be written ({why}); it may hold the new name now. Press Name it again."
                }
            except (Refused, GameRunning) as e:
                return {"error": f"Nothing was written: {e}"}
            except OSError as e:  # locked or the disk full: _commit rolled back
                return {
                    "error": f"Nothing was written: {self._write_reason(e, {file})}."
                }
            stem = Path(r["files"][0]).stem
            line = f"{stem} now has its file's name (it was {r.get('was')}); it opens in the game and here"
            self._note_writes([(r, line)])
            # Not an Undo step: Undo would write back a save whose name is not its file's, which every write
            # refuses; and an earlier Undo kept would undo a change the player did not just make.
            self.last = None
        self.selected = stem
        self.save_cfg(selected=stem)
        return {"done": line, "name": stem}

    def copy_character(self, name, new_name) -> dict:
        """The Character tab's Copy: a second character made from an open one, under the
        name the player typed, in one press."""
        if not self.mgr:
            return {"error": self.problem or "No Save folder yet."}
        why = self._not_now()
        if why:
            return {"error": why}
        if not isinstance(name, str) or not isinstance(new_name, str):
            return {"error": "Which character, and what name?"}
        new = new_name.strip()
        if not new:
            return {"error": "Type a name for the copy."}
        with self.work:
            listed = self.mgr.run("list")["characters"]
        if not any(c.get("editable") is True and c.get("name") == name for c in listed):
            return {"error": "Which character?"}
        if self.mgr.game_running():
            return {
                "game_running": True,
                "error": "Diablo II is running: close it, then press Copy again. "
                "Nothing was written.",
            }
        file = f"{new}.d2s"
        with self.work, self._press():
            try:
                r = self.mgr.run("clone", {"name": name, "new_name": new})
            except PartlyWritten as e:  # the new file could not be taken away again
                why = str(e.cause)
                if isinstance(e.cause, OSError):
                    why = self._write_reason(e.cause, {file})
                return {
                    "error": f"{file} could not be written ({why}), and it may be in "
                    f"the Save folder now, unfinished: delete it in Windows. {name} is "
                    "unchanged."
                }
            except (Refused, GameRunning) as e:
                return {"error": f"Nothing was written: {e}"}
            except OSError as e:  # locked or the disk full: _commit rolled back
                why = self._write_reason(e, {file})
                return {"error": f"Nothing was written: {why}."}
            new = Path(r["files"][0]).stem
            line = f"Copied {name} to {new} (a new save; {name} is unchanged)"
            self._note_writes([(r, line)])
            # Not an Undo step: Undo never deletes a save; and an earlier Undo kept would
            # undo a change the player did not just make.
            self.last = None
        self.selected = new
        self.save_cfg(selected=new)
        return {"done": line, "name": new}

    def settings(self, body: dict) -> dict:
        if "updates" in body:
            self.updates.enabled = bool(body["updates"])
            self.save_cfg(updates=self.updates.enabled)
            self.updates.check(force=self.updates.enabled)
        if "idle_minutes" in body:
            v = int(body["idle_minutes"])
            if v not in (0, 5, 10, 30, 60):
                return {"error": "idle_minutes: 0, 5, 10, 30 or 60"}
            self.idle_minutes = v
            self.save_cfg(idle_minutes=v)
        if "model" in body:
            self.model.select(str(body["model"]))
            self.save_cfg(model=self.model.model.id)
        return {"ok": True}

    def quit(self) -> dict:
        threading.Thread(target=self._shutdown, daemon=True).start()
        return {"ok": True}

    def _shutdown(self) -> None:
        if self.stopping:
            return
        self.stopping = True
        time.sleep(0.3)
        self.model.stop()
        if self.server:
            self.server.shutdown()
        got = self.work.acquire(timeout=10)  # a change being tried finishes first
        try:
            self.trial.close()
        finally:
            if got:
                self.work.release()


def make_handler(app: App):
    page = (HERE / "static" / "index.html").read_text(encoding="utf-8")
    files = {n: (HERE / "static" / n).read_bytes() for n in STATIC}

    class H(BaseHTTPRequestHandler):
        server_version = "bisburg-app"

        def log_message(self, *a):  # quiet: no console
            pass

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in (
                f"127.0.0.1:{app.port}",
                f"localhost:{app.port}",
            )

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
                "frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _authed(self) -> bool:
            return self._host_ok() and secrets.compare_digest(
                self.headers.get("X-Token", ""), app.token
            )

        def do_GET(self):
            if not self._host_ok():
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            u = urllib.parse.urlsplit(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(
                    200,
                    page.replace("__TOKEN__", app.token)
                    .replace("__VERSION__", __version__)
                    .encode(),
                    "text/html; charset=utf-8",
                )
            if (
                u.path.startswith("/static/") and u.path[8:] in files
            ):  # the page's own script and styles
                return self._send(200, files[u.path[8:]], STATIC[u.path[8:]])
            if (
                u.path == "/api/version"
            ):  # no token: an updating page asks it until the new app answers
                return self._json({"version": __version__, "app": "BISburg"})
            if u.path == "/api/state":
                if not self._authed():
                    return self._json({"error": "forbidden"}, 403)
                app.seen(urllib.parse.parse_qs(u.query).get("tab", [None])[0])
                try:
                    return self._json(app.state())
                except Exception as e:
                    log = error_log(app.data, "reading the state for the page")
                    return self._json(
                        {
                            "error": f"BISburg hit a bug ({type(e).__name__}: {e}). {_bug_where(log)}"
                        },
                        500,
                    )
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if not self._authed():
                return self._json({"error": "forbidden"}, 403)
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._json({"error": "too large"}, 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._json({"error": "bad json"}, 400)
            if not isinstance(body, dict):
                return self._json({"error": "bad json"}, 400)
            route = {
                "/api/plan": lambda: app.plan(
                    body.get("text"), body.get("selected"), body.get("commands")
                ),
                "/api/apply": lambda: app.apply(body.get("id")),
                "/api/undo": lambda: app.undo(bool(body.get("force"))),
                "/api/backups": lambda: app.backups(
                    body.get("name"), bool(body.get("stash"))
                ),
                "/api/restore": lambda: app.restore(
                    body.get("name"),
                    body.get("id"),
                    bool(body.get("force")),
                    bool(body.get("stash")),
                ),
                "/api/take_file_name": lambda: app.take_file_name(body.get("file")),
                "/api/copy_character": lambda: app.copy_character(
                    body.get("name"), body.get("new_name")
                ),
                "/api/character": lambda: app.character(
                    body.get("name"), body.get("stats")
                ),
                "/api/change": lambda: app.change(
                    body.get("name"), body.get("steps"), body.get("stats")
                ),
                "/api/item": lambda: app.item(
                    body.get("steps"),
                    body.get("owner"),
                    body.get("key"),
                    body.get("merc"),
                ),
                "/api/find_items": lambda: app.find_items(body.get("q")),
                "/api/find": lambda: app.find_in_saves(
                    body.get("q"), body.get("steps")
                ),
                "/api/make": lambda: app.make(
                    body.get("name"),
                    body.get("n"),
                    body.get("where"),
                    body.get("steps"),
                    body.get("base"),
                ),
                "/api/minmax": lambda: app.minmax(
                    body.get("name"),
                    body.get("mode"),
                    body.get("weapon_set"),
                    body.get("steps"),
                ),
                "/api/build/bases": lambda: app.build_bases(
                    body.get("q"), body.get("quality")
                ),
                "/api/build/options": lambda: app.build_options(
                    body.get("quality"),
                    body.get("base"),
                    body.get("recipe"),
                    body.get("ilvl"),
                ),
                "/api/images": lambda: app.images(body.get("names")),
                "/api/skill_icons": lambda: app.skill_icons(body.get("class")),
                "/api/settings": lambda: app.settings(body),
                "/api/game_dir": lambda: app.use_game_dir(body.get("path")),
                "/api/save_dir": lambda: app.use_save_dir(body.get("path")),
                "/api/save_check": app.save_check,
                "/api/tables/retry": lambda: app.retry_tables(),
                "/api/bye": lambda: app.bye(body.get("tab")),
                "/api/update/check": lambda: (
                    app.updates.check(force=True),
                    {"ok": True},
                )[1],
                "/api/update/install": lambda: app.updates.install(
                    app.data, app._shutdown
                ),
                "/api/model/download": lambda: (app.model.download(), {"ok": True})[1],
                "/api/model/start": lambda: (app.model.start(), {"ok": True})[1],
                "/api/quit": app.quit,
            }.get(self.path)
            if not route:
                return self._json({"error": "not found"}, 404)
            try:
                return self._json(route())
            except Exception as e:  # shown on the page, never a stack trace
                log = error_log(app.data, f"the request {self.path}")
                return self._json(
                    {
                        "error": f"BISburg hit a bug ({type(e).__name__}: {e}). {_bug_where(log)}"
                    },
                    500,
                )

    return H


def startup_log(
    data: Path | None, what: str, detail: str | None = None, name: str = "startup.log"
) -> Path | None:
    """Write what went wrong (the error being handled, with its traceback, unless `detail` says it) to
    startup.log (or `name`) in the app's data folder, else in %TEMP%: the file a player attaches to a GitHub issue."""
    text = (
        f"{time.strftime('%Y-%m-%d %H:%M:%S')}  BISburg {__version__}, {sys.platform}, "
        f"Python {sys.version.split()[0]}: {what}\n{detail or traceback.format_exc()}\n\n"
    )
    for folder in (data, Path(tempfile.gettempdir())):
        if not folder:
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
            p = folder / name
            if p.exists() and p.stat().st_size > 256 * 1024:  # only the recent starts
                p.unlink()
            with p.open("a", encoding="utf-8") as f:
                f.write(text)
            return p
        except OSError:
            continue
    return None


def error_log(data: Path | None, what: str) -> Path | None:
    """errors.log: what failed and the traceback being handled, never a request body."""
    return startup_log(data, what, name="errors.log")


def _file_words(fname: str) -> str:
    """A save file in words: a character by name, or the shared stash of either mode."""
    if fname == HC_STASH_FILE:
        return "the hardcore shared stash"
    return "the shared stash" if fname == STASH_FILE else Path(fname).stem


def _and(words: list) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _cap(text: str) -> str:
    """'the shared stash' at the start of a sentence; a character's name stays as it is."""
    return "T" + text[1:] if text.startswith("the ") else text


def _bug_where(log: Path | None) -> str:
    if not log:
        return f"The error could not be written to a log (is the disk full?). Please report it at {ISSUES}"
    return f"Details are in {log}: please attach that file to a new issue at {ISSUES}"


def tell(message: str) -> None:
    """The app runs without a console (pythonw): a failed start says why in a Windows message box."""
    if winsys.WINDOWS:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, message, "BISburg could not start", 0x10 | 0x10000
            )  # error icon, to the front
            return
        except Exception:
            pass
    if sys.stderr:
        print(message, file=sys.stderr)


def _where(log: Path | None) -> str:
    if not log:
        return "The error could not be written to a log either (is the disk full?)."
    return (
        f"The full error is in:\n{log}\n\nIf starting BISburg again does not help, attach that file to a new "
        f"issue at {ISSUES}"
    )


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _is_bisburg(port: int) -> bool:
    """The program on this port is BISburg (any version answers /api/version), not another one."""
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({})
    )  # never through a proxy
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/version", timeout=3) as r:
            body = json.loads(r.read(4096) or b"{}")
        return (
            isinstance(body, dict)
            and "version" in body
            and body.get("app", "BISburg") == "BISburg"
        )
    except Exception:
        return False


class _Server(ThreadingHTTPServer):
    allow_reuse_address = (
        not winsys.WINDOWS
    )  # on Windows SO_REUSEADDR would share a port another program holds


def _bind(first: int) -> tuple[_Server | None, int, list[str]]:
    """The first of the local ports from `first` on that is free and not reserved by Windows."""
    notes = []
    for port in range(first, first + PORTS_TRIED):
        if _listening(port):
            notes.append(f"127.0.0.1:{port}: in use by another program")
            continue
        try:
            return _Server(("127.0.0.1", port), BaseHTTPRequestHandler), port, notes
        except OSError as e:  # WinError 10013: reserved (Hyper-V, WSL, Docker)
            notes.append(f"127.0.0.1:{port}: {e}")
    return None, 0, notes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="BISburg: edit Project Diablo 2 single-player characters by chatting."
    )
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--save-dir")
    ap.add_argument("--game-dir")
    ap.add_argument("--llama-dir")
    ap.add_argument(
        "--model-url", help="use an already running llama-server (development)"
    )
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument(
        "--stay", action="store_true", help="keep running without a page (development)"
    )
    ap.add_argument(
        "--started-by", default="", help="installer or update (set by the installer)"
    )
    ap.add_argument("--data-dir", help="development: instead of the per-user folder")
    ap.add_argument(
        "--tables", help="development: a table set instead of the install's"
    )
    a = ap.parse_args(argv)
    try:
        data = Path(a.data_dir) if a.data_dir else winsys.data_dir()
    except Exception:
        data = None
    try:
        return _run(a, data)
    except KeyboardInterrupt:
        return 0
    except Exception as e:
        log = startup_log(data, "the app could not start")
        tell(f"BISburg could not start: {e}\n\n{_where(log)}")
        return 1


def _run(a, data: Path | None) -> int:
    for port in range(
        a.port, a.port + PORTS_TRIED
    ):  # already running: just open its page
        if _listening(port) and _is_bisburg(port):
            if not a.no_browser:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return 0
    server, port, notes = _bind(a.port)
    if not server:
        log = startup_log(data, "no local port to listen on", "\n".join(notes))
        tell(
            f"BISburg could not open its page: the local ports {a.port} to {a.port + PORTS_TRIED - 1} on this PC "
            "are all taken by other programs or reserved by Windows (Hyper-V, WSL and Docker reserve blocks of "
            "ports).\n\n"
            + reserved_ports_help("start BISburg again")
            + "\n\n"
            + _where(log)
        )
        return 1
    try:
        app = App(
            port, a.save_dir, a.game_dir, a.llama_dir, a.model_url, a.data_dir, a.tables
        )
    except BaseException:
        server.server_close()
        raise
    server.RequestHandlerClass = make_handler(app)
    app.server = server
    page = f"http://127.0.0.1:{port}/"
    threading.Thread(target=app.warm, daemon=True).start()
    if not a.stay:
        threading.Thread(target=app.watch, daemon=True).start()
    if not a.no_browser:
        if (
            a.started_by == "update"
        ):  # the old page reloads itself; open one only if it does not come back
            threading.Timer(
                20, lambda: None if app.ever_tab else webbrowser.open(page)
            ).start()
        else:
            threading.Timer(0.5, webbrowser.open, (page,)).start()
    try:
        app.server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stopping = True
        app.model.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
