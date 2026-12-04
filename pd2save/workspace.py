"""One pd2save op on one throwaway workspace, in a process of its own: the public profile's save backend.

    python3 -I <repo>/pd2save/workspace.py <workspace> <tables> [<templates>]   (request JSON on stdin)
    python3 -I <repo>/pd2save/workspace.py --socket <state> <tables> [<templates>]

The second form is bisburg.com's (D337.1): systemd starts it per connection (bisburg-worker@.service,
Accept=yes) in an empty network namespace, stdin and stdout the connection. The first line names the
workspace under <state> (`empty` or `visits/<32 hex>`), the rest is the request.

The owner's page reaches pd2save through the SSH forced command on the save host; the public page (bisburg.com,
PD2WEB_PROFILE=public, D287.10) reaches it through this script, with the same request and reply
(pd2save.cli). The web service starts it per request (webui/public.py, WorkspaceTransport) and never
imports pd2save. Before the request is read the worker caps its own CPU time, memory, file size and open
files, and after pd2save is imported every way to open a network connection raises, so a bad upload can
at worst burn its own few seconds. pd2save works on `<workspace>/Save` and `<workspace>/data` only, with the
tables shipped with the deploy (and its level-1 template character, which armory imports start from),
and every write goes through `SaveManager._commit` (_validate + gamecheck).

Only PUBLIC_OPS run: the visitor's own characters, the game tables, never the backups list, staging,
templates, the item pictures (no MPQs on the public server) or the bot's watch list. Restore runs only as
Undo: a backup of the visit's own, of a file it still has (D455.14, restore_refusal).
"""

import sys
from pathlib import Path

# First, before any other import: started as a script, sys.path[0] is this folder; make it the repo root.
ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path[0] = str(ROOT)

import fcntl  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import resource  # noqa: E402

PUBLIC_READ_OPS = frozenset({
    "list", "show", "items", "stash", "item_codes", "find", "skill_info", "export", "import_preview", "link_card",
    "import_file_preview", "forge_options", "forge_preview", "item_edit_preview", "sheet", "whatif", "merc_sheet",
    "merc_whatif", "simulate", "damage_targets", "upgrades",
    "game_item", "game_set", "cube_recipes", "skill_values", "monster_info", "area_info", "drop_chance",
    "breakpoints", "runewords", "drop_index", "drop_find", "drop_source", "drop_area", "drop_corrupted", "drop_rank", "fight_index", "fight_page", "map_index", "map_page",
    "bp_reference", "cube_reference", "corruption_reference",
    "affix_index", "affix_lookup", "affix_search", "affix_table",   # the affix lookup (D905.1), every affix (D1217.1)
    "gem_table",   # the runes and gems pages (D1240.1)
    "skill_index", "skill_page",   # the skill pages (D933.1)
    "merc_index", "merc_page",   # the mercenary pages (D993.1)
    "class_page",   # the class pages (D1086.1)
    "ladder_only",   # the ladder-only page (D1095.1)
    "best_places",   # the uniques and sets indexes' best place (D1174.1)
    "quest_rewards",   # the quest rewards page (D1113.1)
    "patch_changes",   # the Patch changes page (D994.2)
    "area_index", "area_page",     # the area pages (D990.1)
    "monster_index", "monster_page",   # the monster pages (D1223.1)
    "monster_mods",   # the monster modifiers page (D1256.1)
    "base_index", "base_page",     # the item base pages (D991.1)
    "stat_index",   # the stat search (D992.1)
    "gamble_index", "gamble_odds",   # the gambling odds page (D1023.5)
    "gamble_item",   # an item page's every way to get it (D1076.2)
    "gamble_rank",   # the gambling page's levels ranked for an item (D1139.1)
    "craft_index", "craft_calc",   # the crafting calculator (D1108.1)
    "tc_index",   # the treasure class explorer (D1110.1)
    "blockres_index", "blockres_calc",   # the block and resistance calculator (D1118.1)
    "roll_index", "roll_check",   # the roll checker (D1189.1)
    "experience_index", "experience_calc",   # the experience page (D1224.1)
    "drop_plan",   # the farming planner (D1115.1)
})
PUBLIC_WRITE_OPS = frozenset({
    "set_level", "set_stats", "set_skills", "set_gold", "set_quests", "set_quest_states", "set_waypoints",
    "set_progress", "item_add", "item_remove", "item_move", "item_copy", "stash_gold", "stash_currency",
    "import_character", "import_file", "set_mercenary", "merc_equip", "merc_unequip", "forge_item", "item_edit",
    "equip_item", "new_character",   # the empty start (D934.1)
    "restore",   # Undo: the visit's own backup of a file it still has (owner 2026-11-22, D455.14)
})
# A backup id as SaveManager._backup names it: <yyyymmdd-hhmmss.micro>-<4 hex>-<op>
BACKUP_ID = re.compile(r"\d{8}-\d{6}\.\d{6}-[0-9a-f]{4}-[a-z_]{1,40}")
PUBLIC_OPS = PUBLIC_READ_OPS | PUBLIC_WRITE_OPS
# Ops that add a character, and how many a visit holds (webui/public.py MAX_CHARACTERS; a test checks they
# match). The web side counts too, but before the request waits for a worker, so two at once could both pass:
# here the count and the write happen under one lock (D313.6).
ADDS_CHARACTER = frozenset({"import_character", "import_file", "new_character"})
MAX_CHARACTERS = 4
# The refusal of a full visit, word for word webui/public.py VISIT_FULL (a test checks; D947.1)
VISIT_FULL = (f"This visit already holds {MAX_CHARACTERS} characters, the most one visit keeps. Download the ones "
              "you want to keep, then press Start over to add another.")
MAX_REQUEST = 1024 * 1024
# --socket: the workspaces a connection may name, relative to the state folder (webui/public.py Visits)
SOCKET_FOLDER = re.compile(rb"empty|empty/examples|visits/[0-9a-f]{32}")   # examples: D829.2
MAX_WORKSPACE_BYTES = 8 << 20       # characters + their backups; a .d2s is a few KB
LIMITS = {                          # (soft, hard); measured: tables load in 0.1 s, 34 MB resident
    resource.RLIMIT_CPU: (10, 11),
    resource.RLIMIT_AS: (512 << 20, 512 << 20),
    resource.RLIMIT_FSIZE: (4 << 20, 4 << 20),
    resource.RLIMIT_NOFILE: (64, 64),
    resource.RLIMIT_CORE: (0, 0),
}


# Set to "1" by the test suites only (webui/tests/__init__.py, D431.1): the worker then leaves its OOM score
# alone. On a CI runner the "service" is the whole VM, so a worker that volunteers is what the kernel kills
# whenever any job on it runs the VM out of memory. No service sets it.
OOM_KEEP = "PD2_WORKER_KEEP_OOM_SCORE"


def cap_resources() -> None:
    for which, value in LIMITS.items():
        resource.setrlimit(which, value)
    if os.environ.get(OOM_KEEP) == "1":
        return
    try:    # when the service's memory runs out, the kernel kills a worker (one request), not the server
        Path("/proc/self/oom_score_adj").write_text("1000")
    except OSError:
        pass


def cut_network() -> None:
    """Called after every import (ssl and friends subclass socket.socket at import time)."""
    import socket

    def refuse(*_a, **_k):
        raise OSError("the worker has no network")

    for name in ("socket", "create_connection", "getaddrinfo", "socketpair", "fromfd"):
        setattr(socket, name, refuse)


def used_bytes(folder: Path) -> int:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file() and not f.is_symlink())


def refuse(msg: str) -> dict:
    return {"ok": False, "error": msg, "refused": True}


def restore_refusal(save: Path, args: dict) -> "str | None":
    """Undo on bisburg.com (D455.14): only a backup of this visit's own (op_restore confines it to the visit's
    backup folder and writes through _commit, so validate + gamecheck run again), named as _backup names one, of
    a file the visit still has: a restore never adds a character (those come only through upload and import,
    D313.1)."""
    name, backup = args.get("name"), args.get("backup")
    if not isinstance(backup, str) or not BACKUP_ID.fullmatch(backup):
        return "no such backup in this visit"
    if not isinstance(name, str) or not name:
        return "say which character to put back"
    if name.lower() == "shared":
        return None if (save / "pd2_shared.stash").is_file() else "this visit has no shared stash"
    if not any(f.stem.lower() == name.lower() for f in save.glob("*.d2s")):
        return f"this visit has no character named {name[:20]}"
    return None


def run(workspace: Path, tables_dir: Path, raw: bytes, templates: "Path | None" = None) -> dict:
    if len(raw) > MAX_REQUEST:
        return refuse("request too large")
    try:
        req = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return refuse("request is not JSON")
    if not isinstance(req, dict) or req.get("op") not in PUBLIC_OPS or not isinstance(req.get("args") or {}, dict):
        return refuse("that is not available on this page")
    if workspace.is_symlink() or not workspace.is_dir():
        return refuse("no such workspace")
    if req["op"] in PUBLIC_WRITE_OPS and workspace.name == "examples" and workspace.parent.name == "empty":
        return refuse("This is an example. Choose a character to edit.")   # the shipped samples, read only (D829.2)
    if req["op"] in PUBLIC_WRITE_OPS and used_bytes(workspace) > MAX_WORKSPACE_BYTES:
        return refuse("This visit has used all its space. Download your characters and start over.")

    from pd2save import cli
    from pd2save.ops import SaveManager
    from pd2save.tables import load_tables

    cut_network()
    save = workspace / "Save"
    save.mkdir(exist_ok=True)
    mgr = SaveManager(save, None, workspace / "data", tables=load_tables(tables_dir),
                      game_running=lambda: False, writes_enabled=True)
    if templates is not None and templates.is_dir():
        mgr.template_dir = templates   # read only: imports copy the template into a new file via _commit
    # No staging here: nothing runs the game on a workspace, so a write either commits or is refused.
    if req["op"] == "restore":
        why = restore_refusal(save, req.get("args") or {})
        if why:
            return refuse(why)
    if req["op"] not in ADDS_CHARACTER:
        return cli.handle({"op": req["op"], "args": req.get("args") or {}}, mgr)
    with open(workspace / ".adds.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)     # released when the file closes (or the worker dies)
        if sum(1 for _ in save.glob("*.d2s")) >= MAX_CHARACTERS:
            return refuse(VISIT_FULL)
        return cli.handle({"op": req["op"], "args": req.get("args") or {}}, mgr)


def from_socket(argv: list) -> dict:
    """--socket <state> <tables> [<templates>]: `<folder>\n<request>` on stdin (D337.1)."""
    raw = sys.stdin.buffer.read(MAX_REQUEST + 64 + 1)
    name, _, raw = raw.partition(b"\n")
    if not SOCKET_FOLDER.fullmatch(name):
        return refuse("no such workspace")
    workspace = Path(argv[2]) / name.decode()
    try:
        os.chdir(workspace)
    except OSError:
        return refuse("no such workspace")
    return run(workspace, Path(argv[3]), raw, Path(argv[4]) if len(argv) == 5 else None)


def main(argv: list) -> int:
    cap_resources()
    if len(argv) > 1 and argv[1] == "--socket":
        out = refuse("usage: workspace.py --socket <state> <tables> [<templates>]") if len(argv) not in (4, 5) \
            else from_socket(argv)
    elif len(argv) not in (3, 4):
        out = refuse("usage: workspace.py <workspace> <tables> [<templates>]")
    else:
        out = run(Path(argv[1]), Path(argv[2]), sys.stdin.buffer.read(MAX_REQUEST + 1),
                  Path(argv[3]) if len(argv) == 4 else None)
    sys.stdout.write(json.dumps(out, default=str) + "\n")
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
