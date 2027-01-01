"""Try a request on a throwaway copy of the Save folder before the player confirms it (D-owner-2026-12-04-localedit.12).

The commands are resolved and run one after the other on a copy of the folder's characters and shared stashes,
so a later command sees what an earlier one made: "make a level 90 paladin called Hammy and put an enigma on him"
equips the character the request creates, and "level 90 and add 20 strength" adds to the levelled stats. What the
copy refuses (an item the character is too weak to wear) is asked before "Do it", not found after it. The
details the player sees are the difference between the folder's own files and the copy afterwards: from what to
what, item by item, so what they confirm is what will be written.

The real files are only read (`show`, `stash`); `stamp()` lets the app refuse a plan whose files changed since.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import random
import re
import shutil
import stat
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from pd2save import sheet as sheetmod
from pd2save.ops import Refused, SaveManager, item_key, item_keys, stash_owner
from pd2save.tooltip import clean

from .catalog import fold
from .commands import check
from .resolve import Ask, Resolver, Result, Step, _pinned, on_swap

SAVE_GLOBS = ("*.d2s", "*.stash")
# the requirement check's words (pd2save.sheet._reqs_ok, the game's own test with gear counted)
SHORT = re.compile(r"needs (strength|dexterity) (\d+) \(has (\d+)\)")


@dataclass
class Plan:
    steps: list = field(default_factory=list)
    asks: list = field(default_factory=list)
    details: list = field(
        default_factory=list
    )  # one dict per character or stash the plan changes
    created: list = field(
        default_factory=list
    )  # names of the characters the plan makes
    info: list = field(
        default_factory=list
    )  # an import's report, in sections (resolve._import_info)
    refused: list = field(
        default_factory=list
    )  # (step, reason): kept as steps only when strict is False
    stamp: dict = field(
        default_factory=dict
    )  # the touched files as they were: {file: (size, mtime_ns)}
    view: object = None  # rehearse_steps: what `after` made of the copy
    failed: int | None = None  # rehearse_steps: the step the copy refused
    clash: bool = False  # the question is which of the request's own items to wear, or whether to delete one: the
    #                      request was read, nothing else to try


def stamp(save_dir: Path, names=None) -> dict:
    out = {}
    for g in SAVE_GLOBS:
        for f in Path(save_dir).glob(g):
            if names is None or f.name in names:
                st = f.stat()
                out[f.name] = (st.st_size, st.st_mtime_ns)
    return out


def _copy(real: SaveManager, dest: Path) -> SaveManager:
    save = dest / "Save"
    save.mkdir(parents=True)
    for g in SAVE_GLOBS:
        for f in real.save_dir.glob(g):
            dst = save / f.name
            shutil.copy2(f, dst)
            with contextlib.suppress(OSError):
                mode = dst.stat().st_mode
                if not (mode & stat.S_IWRITE):
                    dst.chmod(mode | stat.S_IWRITE)
    data = dest / "data"
    data.mkdir()
    if real.template_dir.is_dir():
        shutil.copytree(real.template_dir, data / "templates")
    # a throwaway copy: written, backed up and checked like the real files, but never flushed to disk
    return SaveManager(
        save,
        real.game_dir,
        data,
        tables=real.tables,
        game_running=lambda: False,
        durable=False,
        prior_backups=frozenset(real._held()) | real._prior_backups,
    )


class Trial:
    """The Character tab's tried copy, kept from one change to the next, so a change tries only itself and not every
    unsaved change before it again. It is used again only while it is still the real folder with the first `done`
    changes run on it: same manager, same tables, same file stamps, and the page's list starts with `done`.
    Anything else (Do it wrote, the game saved, Step back, a PD2 update re-read the tables) makes a fresh copy."""

    def __init__(self) -> None:
        self.dir: tempfile.TemporaryDirectory | None = None
        self.sb: SaveManager | None = None  # the copy's manager
        self.real: SaveManager | None = None  # the manager it was copied from
        self.tables = None  # real.tables at copy time
        self.before: dict = {}  # stamp(real.save_dir) at copy time
        self.done: list = []  # deep copies of the (op, args) run on the copy, in order
        self.steps: list = []  # the plan Steps those made, stat-point steps included
        self.snaps: dict = {}  # {file: _snap(real, file)} read so far

    def fits(self, real: SaveManager, steps: list, now: dict) -> bool:
        """The copy is `real` as stamped `now` with the first len(done) of `steps` run on it."""
        n = len(self.done)
        return (
            self.sb is not None
            and self.real is real
            and self.tables is real.tables
            and self.before == now
            and len(steps) >= n
            and list(steps[:n]) == self.done
        )

    def fresh(self, real: SaveManager, now: dict) -> SaveManager:
        """A fresh copy of `real`; `now` is its stamp taken before copying (a file the game writes meanwhile makes
        the next request copy again, never the other way round)."""
        self.close()
        tables = real.tables
        self.dir = tempfile.TemporaryDirectory(
            prefix="bisburg-try-", ignore_cleanup_errors=True
        )
        try:
            self.sb = _copy(real, Path(self.dir.name))
        except BaseException:
            self.close()
            raise
        self.real, self.tables, self.before = real, tables, now
        return self.sb

    def close(self) -> None:
        """Remove the copy and forget it; twice is fine."""
        d, self.dir = self.dir, None
        self.sb = self.real = self.tables = None
        self.before, self.done, self.steps, self.snaps = {}, [], [], {}
        if d is not None:
            d.cleanup()


class _NewFill:
    """A new item and the edit that fills its sockets, tried as one: the edit is of the item just made, and when
    either half cannot be done neither is, so no item is made with its fillers left off."""

    def __init__(self, plan: Plan, srv: Resolver, make: dict, edit: dict, cur, placed):
        self.plan, self.srv, self.make, self.edit = plan, srv, make, edit
        self.asked, self.stepped = len(plan.asks), len(plan.steps)
        self.placed = placed
        self.was = list(placed)
        d = srv.mgr.save_dir
        self.files = {f: f.read_bytes() for g in SAVE_GLOBS for f in d.glob(g)}
        self.who = srv._who(make, cur)
        self.before = {r["key"] for r in self._rows()}

    def _rows(self) -> list[dict]:
        if isinstance(self.who, Ask):
            return []
        run, out = self.srv.mgr.run, []
        if self.make.get("merc"):
            m = run("show", {"name": self.who, "section": "mercenary"})["mercenary"]
            out = [dict(r, owner=self.who) for r in m.get("items", [])]
        else:
            for o in (self.who, self.srv._shared(self.who)):
                with contextlib.suppress(Refused):  # no shared stash file
                    out += [
                        dict(r, owner=o) for r in run("items", {"owner": o})["items"]
                    ]
        return [r for r in out if r.get("key")]

    def made(self) -> dict | None:
        """The item just made, as Resolver._own_item gives one; None when it was not (its question stands)."""
        if len(self.plan.asks) > self.asked:
            return None
        new = [r for r in self._rows() if r["key"] not in self.before]
        if len(new) != 1:
            name = self.make["item"]
            self.plan.asks.append(
                Ask(f"I can't tell the new {name} from the others. Make it first.")
            )
            return None
        r, merc = new[0], bool(self.make.get("merc"))
        where = "the mercenary" if merc else r["where"].split(" (")[0]
        tab = re.search(r"\d+$", where)
        return {
            "key": r["key"],
            "merc": merc,
            "name": r["name"],
            "place": where,
            "owner": r["owner"],
            "from": self.srv._from(
                self.who, dict(r, container=where, tab=tab and tab.group())
            ),
        }

    def close(self) -> None:
        """After the edit: with a question, everything is put back and each choice carries both commands."""
        asks = self.plan.asks[self.asked :]
        if not asks:
            return
        for f, data in self.files.items():
            f.write_bytes(data)
        del self.plan.steps[self.stepped :]
        self.placed[:] = self.was
        for a in asks:
            for pick in a.picks:
                if len(pick["commands"]) != 1:
                    continue  # the whole request, with a place in it (_full)
                c = pick["commands"][0]
                pick["commands"] = (
                    [self.make, dict(c, item=self.make["item"])]
                    if c.get("do") == "edit"
                    else [c, dict(self.edit, item=c["item"])]
                )


def rehearse(
    rv: Resolver,
    commands: list[dict],
    selected: str | None,
    request: str = "",
    strict: bool = True,
) -> Plan:
    """`strict` (the app): a step the copy refuses becomes a question and the rest of its command is dropped.
    Not strict (the eval): the step is kept, so a case grades what the model understood, not whether the eval
    characters are strong enough for the item."""
    real = rv.mgr
    plan = Plan()
    before = stamp(real.save_dir)
    with tempfile.TemporaryDirectory(prefix="bisburg-try-") as d:
        sb = _copy(real, Path(d))
        srv = Resolver(sb, rv.cat)
        cur = selected
        cmds = srv.swap_order(srv.expand(commands, request))
        fills = {id(e): (c, e) for c, e in srv.new_fills(cmds)}
        makes = {id(c): (c, e) for c, e in fills.values()}
        cmds = [  # each such edit right after the item it fills
            x for c in cmds if id(c) not in fills for x in makes.get(id(c), (c,))
        ]
        pair = None
        srv._cmds = cmds  # "max blizzard, 1 point in teleport": each skills command sees the others
        srv._shield_cache = {}
        placed: list[
            dict
        ] = []  # what this request put on its characters: {"who", "loc", "name", "cmd", "key"}
        gone: list[str] = []  # the names of the items this request deletes
        moved: list[dict] = []  # the items its steps moved (Resolver._moved)
        deleted: list[dict] = []  # the items its steps deleted (Resolver.replaces)
        put_on: list[dict] = []  # the player's own items its steps put on (Resolver._put_on)
        unasked: set[int] = set()  # remove commands the request does not ask for
        unmade: set[str] = set()  # new characters the copy refused to make (strict)
        for at, cmd in enumerate(cmds):
            if (
                unmade
                and cmd.get("do") != "ask"
                and (not cmd.get("character") or fold(str(cmd["character"])) in unmade)
            ):
                continue  # it was for the character that is not made: the refusal is the question
            if id(cmd) in makes:
                pair = _NewFill(plan, srv, *makes[id(cmd)], cur, placed)
            elif id(cmd) in fills:
                new = pair.made()
                if new is None:
                    pair.close()
                    continue
                srv._new_item = new
            srv._swap_hand = (
                _free_hand(placed, srv._who(cmd, cur)) if on_swap(cmd) else None
            )
            srv._beside_shield = srv.beside_shield(cmd, cmds, cur)
            srv._beside_weapon = srv.beside_weapon(cmd, cmds, cur)
            srv._moved, srv._put_on = moved, put_on
            try:
                res = srv.resolve([cmd], cur, request)
                if deleted and cmd.get("do") == "equip":
                    no = srv.replaces(cmd, res, cur, deleted)
                    if no:  # never a new one for an item it deletes: the player picks, nothing is done
                        return Plan(asks=[no], clash=True)
                if srv._none_there:  # the request was read: no other reading of it, and nothing is done
                    return _none_there(rv, plan, res, cmd, cmds, cur, request, unasked)
            finally:
                srv._moved, srv._put_on = [], []
                srv._swap_hand = None
                srv._beside_shield = False
                srv._beside_weapon = ""
                srv._new_item = None
            if request and cmd.get("do") == "remove":
                no = srv.unasked_delete(cmd, res, cur, request, gone)
                if no:
                    unasked.add(id(cmd))
                    plan.clash = True
                    res = Result(asks=[no])
            plan.asks += res.asks
            plan.info += res.info
            # only an equip that follows asks what was moved, deleted or put on
            later = any(c.get("do") == "equip" for c in cmds[at + 1 :])
            lists: dict = {}  # each owner's items before this command
            for s in res.steps:
                was: dict = {}
                lay = None
                try:
                    if later and s.args.get("key") and s.op in _OWN_STEPS:
                        lay = _lies(sb, s.args["owner"], s.args["key"], lists)
                    p = _put_on(sb, s, placed) if s.op == "item_remove" else None
                    if p:  # "wear it" and "delete it" of one item the player has: nothing is done
                        own = (p["who"], srv._shared(p["who"]))
                        has = (_lies(real, o, p["key"], {}) for o in own)
                        d = next((x for x in has if x), None)
                        if d:
                            ask = srv.wear_or_delete(p["cmd"], p["who"], d)
                            return Plan(asks=[ask], clash=True)
                    if s.op == "equip_item":
                        was = _worn(sb, s.args["name"])
                        if not s.args.get("slot") and not on_swap(cmd):
                            _choose_slot(sb, s, placed, _named(cmds[at + 1 :], s, cur))
                    # written with the same seed, a new item has the key the later steps of this plan name it by
                    s.seed = s.seed or f"{random.getrandbits(64):016x}"
                    random.seed(s.seed)
                    try:
                        done = sb.run(s.op, s.args)
                    finally:
                        random.seed()
                    _pin_tab(s, done)
                except Refused as e:
                    fix = _with_points(sb, s, e)
                    random.seed()
                    if fix:
                        plan.steps += fix
                    else:
                        plan.refused.append((s, str(e)))
                        if strict:
                            if s.op == "new_character":
                                unmade.add(fold(str(s.args.get("name", ""))))
                            plan.asks.append(
                                _full(s, e, cmd, cmds)
                                or Ask(f"I can't do this: {s.line}. {_reason(e)}")
                            )
                            break
                except (EOFError, ValueError, KeyError, IndexError, TypeError) as e:
                    # the save tool tripped on the trial copy (nothing of the player's is touched): a question,
                    # never a dead answer
                    plan.refused.append((s, f"{type(e).__name__}: {e}"))
                    plan.asks.append(
                        Ask(
                            f"I can't do this: {s.line}. The save tool could not make it."
                        )
                    )
                    break
                if s.op == "equip_item":
                    clash = _clash(sb, s, cmd, was, placed, cmds, fills)
                    if clash:  # two items of this request for one place: the player picks, nothing is done
                        asks = [clash]
                        for c in cmds[at + 1 :] if request else ():
                            if c.get("do") == "remove":
                                r = srv.resolve([c], cur, request)
                                no = srv.unasked_delete(c, r, cur, request, gone)
                                if no:
                                    unasked.add(id(c))
                                    asks.append(no)
                        _drop_unasked(asks, unasked)
                        return Plan(asks=asks, clash=True)
                if lay and s.op == "item_remove":
                    deleted.append(dict(lay, who=srv._who(cmd, cur)))
                elif lay and s.op != "item_move":
                    was_in = [x["places"] for x in moved if x["key"] == lay["key"]]
                    put_on.append(dict(lay, places={lay["place"]}.union(*was_in)))
                elif lay:
                    _track(moved, lay, s, done)
                plan.steps.append(s)
                if s.op in ("new_character", "import_character") and s.args.get("name"):
                    cur = s.args[
                        "name"
                    ]  # what follows without a name is about the new character
                    plan.created.append(cur)
            if id(cmd) in fills:
                pair.close()
        _drop_unasked(plan.asks, unasked)
        _finish(plan, real, sb, before)
    return plan


def _drop_unasked(asks: list[Ask], unasked: set[int]) -> None:
    """A choice that carries the rest of the request is run without its words: the remove commands the request does
    not ask for (by id) are left out of it."""
    for pick in (p for a in asks for p in a.picks):
        pick["commands"] = [c for c in pick["commands"] if id(c) not in unasked]


# the steps about an item the player has, by its key, that a later equip of the request has to know of
_OWN_STEPS = ("item_move", "item_remove", "equip_item", "merc_equip")


def _none_there(
    rv: Resolver, plan: Plan, res: Result, cmd, cmds, cur, request, unasked
) -> Plan:
    """The plan for an equip whose named place has no copy: its question and no step. The copies it lists are those
    of the real files, as the steps before it (a move) are not done either."""
    now = Resolver(rv.mgr, rv.cat)
    now._cmds = cmds
    if plan.steps and not plan.created:
        again = now.resolve([cmd], cur, request)
        res = again if now._none_there else res
    if len(cmds) > 1:
        res.asks[0].question = "Nothing is changed. " + res.asks[0].question
    asks = plan.asks + res.asks
    _drop_unasked(asks, unasked)
    return Plan(asks=asks, clash=True)


def _put_on(sb: SaveManager, s: Step, placed: list[dict]) -> dict | None:
    """The entry of `placed` for the player's own item that a delete step is about, when this request put it on."""
    key = s.args["key"]
    on = [
        p
        for p in placed
        if p["who"] == s.args["owner"]
        and str(p["key"] or "").split("-")[0] == key.split("-")[0]
    ]
    if not on:
        return None
    items = sb.load_char(s.args["owner"])[1].items.items
    it = next((o for o, k in zip(items, item_keys(items)) if k == key), None)
    if it is None or it.mode != sheetmod.MODE_EQUIPPED:
        return None
    return next((p for p in on if p["loc"] == it.location), None)


def _lies(sb: SaveManager, owner: str, key: str, lists: dict) -> dict | None:
    """Where an item of `owner` is: {"owner", "key", "name", "place"}. `lists`: the listings read so far."""
    if owner not in lists:
        try:
            lists[owner] = sb.run("items", {"owner": owner})["items"]
        except Refused:  # no shared stash file
            lists[owner] = []
    for r in lists[owner]:
        if r.get("key") == key:
            name = re.sub(r" [(][^)]*[)]$", "", clean(r.get("name") or ""))
            place = str(r.get("where") or "").split(" ")[0]
            return {"owner": owner, "key": key, "name": name, "place": place}
    return None


def _track(moved: list[dict], lay: dict, s: Step, done: dict) -> None:
    """After a move step: the item under its key and owner now, with every place the request took it from."""
    old = [x for x in moved if (x["owner"], x["key"]) == (lay["owner"], lay["key"])]
    moved[:] = [x for x in moved if x not in old]
    places = {lay["place"]}.union(*(x["places"] for x in old))
    owner = s.args.get("to_owner") or lay["owner"]
    moved.append(
        {"owner": owner, "key": done["item"], "name": lay["name"], "places": places}
    )


RINGS = (sheetmod.SLOT_LOC["right ring"], sheetmod.SLOT_LOC["left ring"])


def _worn(sb: SaveManager, who: str) -> dict:
    """What `who` wears, both weapon sets: {body location: item}."""
    _, ch = sb.load_char(who)
    return {o.location: o for o in ch.items.items if o.mode == sheetmod.MODE_EQUIPPED}


def _free_hand(placed: list[dict], who) -> str | None:
    """The hand of weapon set II this request's earlier items left free; None when none or both are taken."""
    right, left = sheetmod.HANDS[2]
    taken = {p["loc"] for p in placed if p["who"] == who} & {right, left}
    if taken == {right}:
        return "left hand"
    if taken == {left}:
        return "right hand"
    return None


def _named(later: list[dict], s: Step, cur: str | None) -> set[str]:
    """The slots the request's later commands name for the character of step `s`: an item without a slot leaves
    them free."""
    who = fold(s.args["name"])
    return {
        c["slot"]
        for c in later
        if c.get("do") == "equip"
        and c.get("slot")
        and not c.get("merc")
        and fold(str(c.get("character") or cur or "")) == who
    }


def _choose_slot(sb: SaveManager, s: Step, placed: list[dict], named: set[str]) -> None:
    """The slot of an equip step that names none, written into the step before it is tried. A ring takes an empty
    finger, else one this request did not fill. A weapon takes the right hand, or the left one beside a weapon
    this request put in the right, when the class can hold both. Anything else keeps its own place."""
    t, who = sb.tables, s.args["name"]
    spec = {k: v for k, v in s.args.items() if k not in ("name", "slot", "weapon_set")}
    it = sb._whatif_item(who, sb._item_spec(**spec))[0]
    choices = sheetmod.slot_choices(t, it)
    _, ch = sb.load_char(who)
    worn = _worn(sb, who)
    mine = {p["loc"] for p in placed if p["who"] == who}
    if "right ring" in choices:
        names = ("right ring", "left ring")
        locs = dict(zip(names, RINGS))
        free = [n for n in names if locs[n] not in mine and n not in named]
        slot = next((n for n in free if locs[n] not in worn), (free or names)[0])
    elif "left hand" in choices and t.is_type(it.code, "weap"):
        if sheetmod.hands_misfit(t, it, it, ch.class_id):
            return  # this class never holds two of these
        ws = s.args.get("weapon_set") or sheetmod.compute(ch, t)["weapon_set"]
        right, left = sheetmod.HANDS[ws]
        beside = (
            right in mine
            and right in worn
            and not sheetmod.hands_misfit(t, it, worn[right], ch.class_id)
        ) or "right hand" in named
        slot = (
            "left hand"
            if beside and left not in mine and "left hand" not in named
            else "right hand"
        )
    else:
        return
    s.args["slot"] = slot
    s.line = s.line.replace(f" on {who};", f" on {who} ({slot});", 1)


def _clash(
    sb: SaveManager,
    s: Step,
    cmd: dict,
    was: dict,
    placed: list[dict],
    cmds: list[dict],
    fills: dict,
) -> Ask | None:
    """After an equip step ran on the copy (`was`: what was worn before it): record what it put on, or, when it
    took off an item this request put on a step before (a third ring, two weapons for a character that holds one,
    a two-handed weapon and a shield), the question which to wear. Each choice is the request without the rest."""
    who = s.args["name"]
    now = _worn(sb, who)

    def same(loc: int) -> bool:
        return loc in now and item_key(now[loc]) == item_key(was[loc])

    # one an earlier step took off again on purpose is no longer this request's
    placed[:] = [p for p in placed if p["who"] != who or p["loc"] in was]
    lost = [p for p in placed if p["who"] == who and not same(p["loc"])]
    own = s.args.get("key")  # an item the character has
    new = [
        {
            "who": who,
            "loc": k,
            "name": o.describe(sb.tables)["name"],
            "cmd": cmd,
            "key": own,
        }
        for k, o in now.items()
        if k not in was or not same(k)
    ]
    if not lost:
        placed += new
        return None
    b = new[0] if new else {"name": cmd.get("item", ""), "cmd": cmd, "loc": None}
    locs = {p["loc"] for p in lost}
    if locs & set(RINGS):  # any two of the three
        rings = [p for p in placed if p["who"] == who and p["loc"] in RINGS] + [b]
        sets = [[p for p in rings if p is not out] for out in reversed(rings)]
        q = (
            f"{_and(rings)} can't all be worn: there are two ring fingers. Which go on?"
            if len(rings) > 2
            else f"{_and(rings)} can't both go on the same finger. Which one goes there?"
        )
        every = rings
    else:
        every, sets = [*lost, b], [lost, [b]]
        both = f"{_and(every)} can't {'both' if len(every) == 2 else 'all'}"
        holds = (
            "holds a weapon and a shield (two weapons only for a Barbarian, or an Assassin with two claws), and a "
            "two-handed weapon takes both hands."
        )
        if on_swap(cmd):
            q = f"{both} go on weapon set II: it {holds} Which one goes there?"
        elif locs & {*sheetmod.HANDS[1], *sheetmod.HANDS[2]}:
            q = f"{both} be held: a character {holds} Which one goes on?"
        else:
            q = f"{both} be worn in the same place. Which one goes on?"
    labels, picks = [], []
    for keep in sets:
        label = _and(keep)
        if label in labels:  # three of the same ring
            continue
        labels.append(label)
        drop = {id(p["cmd"]) for p in every if not any(p is k for k in keep)}
        if drop & {id(k["cmd"]) for k in keep}:
            continue  # one command made both
        # a choice is run without the request's words, so "my soj" is named by its key, or a new one would be made
        pins = {
            id(p["cmd"]): _pinned(p["name"], p["key"]) for p in keep if p.get("key")
        }
        rest = [
            dict(c, item=pins[id(c)]) if pins.get(id(c)) else c
            for c in cmds
            if id(c) not in drop
            and not (id(c) in fills and id(fills[id(c)][0]) in drop)
        ]
        if 0 < len(rest) <= 4 and not any(check(c) for c in rest):
            picks.append({"label": label, "commands": rest})
    return Ask(q, labels, picks if len(picks) == len(labels) else [])


def _and(items: list[dict]) -> str:
    names = [p["name"] for p in items]
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


def _finish(
    plan: Plan,
    real: SaveManager,
    sb: SaveManager,
    before: dict,
    snaps: dict | None = None,
) -> None:
    """The files the copy changed: their stamps as they were, and the from-to details. `snaps` (a Trial's): the
    real files' snapshots read so far, kept while the real files are as stamped in `before`."""
    after = stamp(sb.save_dir)
    touched = sorted(
        n for n in after if before.get(n, (None,))[0] is None or _differs(real, sb, n)
    )
    plan.stamp = {n: before.get(n) for n in touched}
    for n in touched:
        try:
            if n not in before:
                was = None
            elif snaps is None:
                was = _snap(real, n)
            else:
                if n not in snaps:
                    snaps[n] = _snap(real, n)
                was = snaps[n]
            plan.details.append(_diff(n, was, _snap(sb, n)))
        except (Refused, ValueError, KeyError):
            plan.details.append({"who": n, "rows": [], "note": "changed"})


def rehearse_steps(
    real: SaveManager,
    steps: list[tuple[str, dict]],
    describe,
    after=None,
    keep: Trial | None = None,
) -> Plan:
    """The Character tab's changes (charview.check made them (operation, arguments)), tried in order on a copy.
    `describe(copy, op, args)` words a step from the copy just before it runs. The first step the copy refuses
    ends the run: `failed` is its index and the reason is the plan's question, nothing after it is tried.
    `after(copy)` is kept as `view`: the page draws the copy, so the next change is made on what these made.
    `keep` (the app's Trial): the copy is kept for the next call, which runs only the steps added since; when the
    files, the tables or an earlier step differ, or a step was refused, the next call starts on a fresh copy."""
    plan = Plan()
    before = stamp(real.save_dir)
    base = _seed(before)
    if keep is None:
        with tempfile.TemporaryDirectory(prefix="bisburg-try-") as d:
            sb = _copy(real, Path(d))
            _run_steps(plan, sb, steps, 0, base, describe)
            if after and plan.failed is None:
                plan.view = after(sb)
            _finish(plan, real, sb, before)
        return plan
    ok = False
    try:
        if keep.fits(real, steps, before):
            start = len(keep.done)
            plan.steps = list(keep.steps)
        else:
            keep.fresh(real, before)
            start = 0
        _run_steps(plan, keep.sb, steps, start, base, describe, keep)
        if after and plan.failed is None:
            plan.view = after(keep.sb)
        _finish(plan, real, keep.sb, before, keep.snaps)
        ok = plan.failed is None
    finally:
        if not ok:  # refused or broken: the next request starts on a fresh copy
            keep.close()
    return plan


def _run_steps(
    plan: Plan,
    sb: SaveManager,
    steps: list,
    start: int,
    base: str,
    describe,
    keep: Trial | None = None,
) -> None:
    """steps[start:] on the copy, each with the seed and page of its place in the whole list. `keep`: each step
    the copy took is recorded as done."""
    try:
        for i in range(start, len(steps)):
            op, args = steps[i]
            was = (
                copy.deepcopy((op, args)) if keep is not None else None
            )  # before the run: an op may change args
            try:
                s = Step(op, args, describe(sb, op, args), f"{base}:{i}", page=i)
                try:
                    random.seed(s.seed)
                    sb.run(op, args)
                except Refused as e:
                    fix = _with_points(sb, s, e)
                    if not fix:
                        raise
                    for f in fix:
                        f.page = i
                    plan.steps += fix
            except Refused as e:
                plan.failed = i
                plan.asks.append(Ask(_plain(e)))
                break
            plan.steps.append(s)
            if keep is not None:
                keep.done.append(was)
                keep.steps = list(plan.steps)
    finally:
        random.seed()


def _seed(stamps: dict) -> str:
    """One value per state of the Save folder: the same in every trial of a growing list of changes and when
    that list is written, another once anything was written."""
    return hashlib.sha1(repr(sorted(stamps.items())).encode()).hexdigest()[:16]


def peek(
    real: SaveManager, steps: list[tuple[str, dict]], read, keep: Trial | None = None
):
    """`read(copy)` after `steps` ran on a copy of the Save folder: a question about the unsaved state (what can
    this item be changed to?). Nothing is planned and nothing is kept; a refused step is the caller's Refused.
    `keep` (the app's Trial): when its copy is exactly `steps` on the real files, `read` runs on it and nothing is
    copied or run; else a throwaway copy as without it, and the kept one is left as it is. `read` only reads: a
    kept copy it changed is dropped."""
    now = stamp(real.save_dir)
    if (
        keep is not None
        and keep.fits(real, steps, now)
        and len(steps) == len(keep.done)
    ):
        sb = keep.sb
        mark = stamp(sb.save_dir)
        try:
            random.seed()
            return read(sb)
        finally:
            if stamp(sb.save_dir) != mark:
                keep.close()
    base = _seed(now)
    with tempfile.TemporaryDirectory(prefix="bisburg-try-") as d:
        sb = _copy(real, Path(d))
        try:
            for i, (op, args) in enumerate(steps):
                s = Step(op, args, "", f"{base}:{i}")
                try:
                    random.seed(s.seed)
                    sb.run(op, args)
                except Refused as e:
                    if not _with_points(sb, s, e):
                        raise
        finally:
            random.seed()
        return read(sb)


def _plain(e: Exception) -> str:
    s = str(e).rstrip(".")
    return s[:1].upper() + s[1:] + "."


def _with_points(sb: SaveManager, s: Step, err: Exception) -> list[Step] | None:
    """An equip or character item edit the character is short of strength or dexterity for, when its stat points
    to spend cover the gap: the stats step that spends exactly what is missing (as the game counts it, gear
    included), then the step again, both on the copy. Returned to be shown as their own lines; None leaves the
    copy as it was."""
    if s.op == "equip_item":
        name = s.args["name"]
    elif s.op == "item_edit" and not s.args.get("merc"):
        name = s.args.get("owner")
        if not name or stash_owner(name) is not None:
            return None
    else:
        return None
    path = next(
        (f for f in sb.save_dir.glob("*.d2s") if f.stem.lower() == name.lower()), None
    )
    if path is None:
        return None
    keep = path.read_bytes()
    out, e = [], err
    for _ in range(2):  # strength, then dexterity
        m = SHORT.search(str(e))
        if not m:
            break
        stat, need, have = m.group(1), int(m.group(2)), int(m.group(3))
        st = sb.run("show", {"name": name, "section": "stats"})["stats"]
        pts, base = int(st.get("statpts") or 0), int(st.get(stat) or 0)
        gap = need - have
        if gap <= 0 or gap > pts:
            break
        fix = Step(
            "set_stats",
            {"name": name, stat: base + gap, "statpts": pts - gap},
            f"{name}: {stat} {base} -> {base + gap} (spends {gap} of the {pts} stat points to spend, "
            f"to wear what comes next)",
        )
        try:
            sb.run(fix.op, fix.args)
            out.append(fix)
            if s.seed is not None:
                random.seed(s.seed)
            sb.run(s.op, s.args)
            return out
        except Refused as e2:
            e = e2
    path.write_bytes(keep)  # not enough: the copy goes back to how it was
    return None


def _pin_tab(s: Step, res) -> None:
    """A step that tried the shared stash's tabs in order (resolve._PLACE): pinned to the tab(s) the copy put the
    item in, so the write uses those and the plan line names them ("in the shared stash (tab 2)")."""
    where = s.args.get("where", "")
    placed = res.get("placed") if isinstance(res, dict) else None
    if (
        "," not in where
        or not placed
        or not all(k.startswith("shared tab ") for k in placed)
    ):
        return
    tabs = [k.rsplit(" ", 1)[1] for k in placed]
    s.args["where"] = ",".join(f"shared:{t}" for t in tabs)
    i = s.line.rfind("shared stash")
    if i >= 0:
        j = i + len("shared stash")
        s.line = (
            s.line[:j]
            + (f" (tab {tabs[0]})" if len(tabs) == 1 else f" (tabs {', '.join(tabs)})")
            + s.line[j:]
        )


def _full(s: Step, e: Exception, cmd: dict, cmds: list) -> Ask | None:
    """An item for the inventory (none named) that has no room there: the question whether it goes to the
    stash or the shared stash instead, each choice the request with that place in it."""
    if (
        s.op not in ("item_add", "forge_item", "item_copy")
        or s.args.get("where") != "inventory"
        or cmd.get("where")
        or not str(e).startswith("no room")
        or cmd.get("do") not in ("give", "forge", "copy")
    ):
        return None
    opts = [
        ("Put it in the stash", "stash"),
        ("Put it in the shared stash", "shared stash"),
    ]
    picks = []
    for label, where in opts:
        rest = [dict(c, where=where) if c is cmd else c for c in cmds]
        if 0 < len(rest) <= 4 and not any(check(c) for c in rest):
            picks.append({"label": label, "commands": rest})
    return Ask(
        f"I can't do this: {s.line}. {s.args.get('owner', 'The')}'s inventory has no room for it. Put it "
        "in the stash or the shared stash instead?",
        [label for label, _ in opts],
        picks if len(picks) == len(opts) else [],
    )


def _reason(e: Exception) -> str:
    s = str(e).rstrip(".")
    if "needs strength" in s or "needs dexterity" in s or "needs level" in s:
        return (
            s[:1].upper()
            + s[1:]
            + '. Raise it first in the same message, or say "give" to put the item in '
            "the inventory instead."
        )
    return s[:1].upper() + s[1:] + "."


def _differs(real: SaveManager, sb: SaveManager, name: str) -> bool:
    a, b = real.save_dir / name, sb.save_dir / name
    return not a.exists() or a.read_bytes() != b.read_bytes()


# ------------------------------------------------------------------ what the player sees
def _item(d: dict, owner: str = "") -> dict:
    where = d.get("where", "").split(" (")[0]
    return {
        "name": d.get("name", "?"),
        "quality": d.get("quality", ""),
        "runeword": bool(d.get("runeword")),
        "base": d.get("base", ""),
        "where": (owner + where).strip(),
        "lines": d.get("lines", []),
        "req": d.get("req", {}),
        "sockets": d.get("sockets", 0),
        "socketed": d.get("socketed", []),
        "ethereal": bool(d.get("ethereal")),
        "defense": d.get("defense"),
        "quantity": d.get("quantity"),
        "durability": d.get("durability"),
        "unidentified": bool(d.get("unidentified")),
        "broken": bool(d.get("broken")),
        "inv": d.get("inv", ""),
        "personalized": d.get("personalized") or "",
        "set_lines": _set_lines(d),
    }


def _set_lines(d: dict) -> list:
    """A set item's own bonus lines, flat, each with what turns its list on (" (2 Items)"; Item.describe's
    set_requires), so a preview shows them and an edited partial-set roll diffs like any other line."""
    lists = d.get("set_lines") or []
    reqs = list(d.get("set_requires") or []) + [""] * len(lists)
    return [
        f"{line} {req}" if req else line
        for lst, req in zip(lists, reqs)
        for line in lst
    ]


def _snap(mgr: SaveManager, file: str) -> dict:
    if file.endswith(".stash"):
        st = mgr.run("stash", {"hardcore": "_hc_" in file})
        cur = st["summary"].get("currency") or {}
        return {
            "kind": "stash",
            "gold": st["summary"].get("gold", 0),
            "counters": {_counter_name(mgr, c): n for c, n in cur.items()},
            "items": [_item(i) for i in st["items"]],
        }
    s = mgr.run("show", {"name": file[:-4], "section": "all"})
    sm, stv = s["summary"], s["stats"]
    merc = s.get("mercenary") or {}
    items = [_item(i) for i in s.get("items", [])]
    if merc.get("present"):
        items += [_item(i, "mercenary ") for i in merc.get("items", [])]
    items += [_item(i, "corpse ") for i in (s.get("corpse") or {}).get("items", [])]
    quests = {
        d: f"{sum(q['done'] for a in acts for q in a['quests'])}/{sum(len(a['quests']) for a in acts)}"
        for d, acts in (s.get("quests") or {}).items()
    }
    wps = {
        d: f"{sum(1 for w in ws if w['on'])}/{len(ws)}"
        for d, ws in (s.get("waypoints") or {}).items()
    }
    return {
        "kind": "character",
        "class": sm.get("class"),
        "items": items,
        "rows": {
            "Mode": "hardcore" if sm.get("hardcore") else "softcore",
            **(
                {"Dead": "yes" if sm.get("died") else "no"}
                if sm.get("hardcore")
                else {}
            ),
            "Level": sm.get("level"),
            "Strength": stv.get("strength"),
            "Dexterity": stv.get("dexterity"),
            "Vitality": stv.get("vitality"),
            "Energy": stv.get("energy"),
            "Stat points to spend": stv.get("statpts", 0),
            "Skill points to spend": stv.get("newskills", 0),
            "Life": stv.get("maxhp"),
            "Mana": stv.get("maxmana"),
            "Gold": sm.get("gold", 0),
            "Stash gold": sm.get("stash_gold", 0),
            "Difficulty": sm.get("difficulty_unlocked"),
            **{f"Quests done ({d})": v for d, v in quests.items()},
            **{f"Waypoints ({d})": v for d, v in wps.items()},
            **(
                {
                    "Mercenary": (
                        f"{merc.get('hireling')} ({merc.get('variant')}), level {merc.get('level')}"
                        + (", dead" if merc.get("dead") else "")
                    )
                }
                if merc.get("present")
                else {}
            ),
        },
        "skills": {k["name"]: k["points"] for k in s.get("skills", [])},
    }


def _counter_name(mgr: SaveManager, code: str) -> str:
    try:
        return " ".join(clean(mgr.tables.item_name(code)).split()) or code
    except (KeyError, AttributeError):
        return code


def _ikey(i: dict) -> tuple:
    return (
        i["name"],
        tuple(i["lines"]),
        i["where"],
        i.get("defense"),
        i.get("sockets", 0),
        tuple(i.get("socketed") or ()),
        bool(i.get("ethereal")),
        i.get("quantity"),
        i.get("durability"),
        bool(i.get("unidentified")),
        i.get("personalized", ""),
        tuple(i.get("set_lines") or ()),
        bool(i.get("broken")),
    )


def _title_without_base(i: dict) -> str:
    name, base = i.get("name") or "", i.get("base") or ""
    suffix = f" ({base})"
    return name[: -len(suffix)] if base and name.endswith(suffix) else ""


def _diff(file: str, a: dict | None, b: dict) -> dict:
    stash = b["kind"] == "stash"
    who = (
        ("Hardcore shared stash" if "_hc_" in file else "Shared stash")
        if stash
        else file[:-4]
    )
    out = {
        "who": who,
        "new": a is None,
        "class": b.get("class"),
        "rows": [],
        "skills": [],
        "added": [],
        "removed": [],
        "moved": [],
        "changed": [],
    }
    if stash:
        if not a or a["gold"] != b["gold"]:
            out["rows"].append(
                ["Gold", f"{a['gold']:,}" if a else "", f"{b['gold']:,}"]
            )
        ac, bc = (a or {}).get("counters") or {}, b.get("counters") or {}
        for k in sorted(
            set(ac) | set(bc)
        ):  # the runes, gems, keys... kept as numbers: from-to like gold
            if ac.get(k, 0) != bc.get(k, 0):
                out["rows"].append(
                    [
                        f"{k} (counter)",
                        f"{ac.get(k, 0):,}" if a else "",
                        f"{bc.get(k, 0):,}",
                    ]
                )
    else:
        for k, v in b["rows"].items():
            old = a["rows"].get(k) if a else None
            if a is None or old != v:
                out["rows"].append([k, _fmt(old) if a else "", _fmt(v)])
        for k, v in b["skills"].items():
            old = a["skills"].get(k, 0) if a else 0
            if old != v:
                out["skills"].append([k, old, v])
    ca = Counter(_ikey(i) for i in (a["items"] if a else []))
    cb = Counter(_ikey(i) for i in b["items"])
    byk = {_ikey(i): i for i in (a["items"] if a else []) + b["items"]}
    removed = list((ca - cb).elements())
    added = list((cb - ca).elements())
    for k in list(removed):  # same item, same properties, another place: a move
        m = next((x for x in added if (x[0], x[1], x[3:]) == (k[0], k[1], k[3:])), None)
        if m:
            out["moved"].append({"name": k[0], "from": k[2], "to": m[2]})
            removed.remove(k)
            added.remove(m)
    for k in list(
        removed
    ):  # same item, same place, other lines or attributes: edited in place
        m = next((x for x in added if x[0] == k[0] and x[2] == k[2]), None)
        if m:
            out["changed"].append(
                {
                    "name": k[0],
                    "where": k[2],
                    "old": byk[k],
                    "new": byk[m],
                    "lines": _line_diff(list(k[1]), list(m[1])),
                    "set_lines": _line_diff(
                        list(byk[k].get("set_lines") or ()),
                        list(byk[m].get("set_lines") or ()),
                    ),
                }
            )
            removed.remove(k)
            added.remove(m)
    for k in list(
        removed
    ):  # same place, name changed in place (base upgrade, rare/crafted rename, runeword formed/cleared)
        ok = byk[k]
        q = ok.get("quality")
        title = (
            _title_without_base(ok)
            if q in ("unique", "set") and not ok.get("runeword")
            else ""
        )
        m = next(
            (
                x
                for x in added
                if x[2] == k[2]
                and byk[x].get("quality") == q
                and (
                    (
                        title
                        and not byk[x].get("runeword")
                        and _title_without_base(byk[x]) == title
                    )
                    or (
                        q in ("rare", "crafted")
                        and ok.get("base")
                        and ok.get("base") == byk[x].get("base")
                    )
                    or (
                        bool(ok.get("runeword")) != bool(byk[x].get("runeword"))
                        and (ok.get("base") or ok.get("name"))
                        == (byk[x].get("base") or byk[x].get("name"))
                    )
                )
            ),
            None,
        )
        if m:
            out["changed"].append(
                {
                    "name": m[0],
                    "where": k[2],
                    "old": ok,
                    "new": byk[m],
                    "lines": _line_diff(list(k[1]), list(m[1])),
                    "set_lines": _line_diff(
                        list(ok.get("set_lines") or ()),
                        list(byk[m].get("set_lines") or ()),
                    ),
                }
            )
            removed.remove(k)
            added.remove(m)
    out["added"] = [byk[k] for k in added]
    out["removed"] = [byk[k] for k in removed]
    return out


def _line_diff(a: list, b: list) -> list:
    """The lines of an edited item in the new order, each [mark, text]: "" kept, "-" gone, "+" new; a changed
    line's old text comes right before its new one."""
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out += [["", line] for line in a[i1:i2]]
        elif (
            op == "replace" and i2 - i1 == j2 - j1
        ):  # line for line: each old value next to its new one
            for x, y in zip(a[i1:i2], b[j1:j2]):
                out += [["-", x], ["+", y]]
        else:
            out += [["-", line] for line in a[i1:i2]] + [
                ["+", line] for line in b[j1:j2]
            ]
    return out


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, int) and abs(v) >= 10000:
        return f"{v:,}"
    return str(v)
