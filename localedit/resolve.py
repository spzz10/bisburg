"""Commands -> pd2save ops the player confirms (D-owner-2026-12-04-localedit.4).

`resolve` turns the model's commands into `Step`s: one pd2save write op with its arguments and a line saying
what it will do, or an `Ask` when a name matches nothing or several things. Nothing is written here; the app
shows the lines and runs the steps only after the player says yes, each through `SaveManager.run` (backup,
re-parse, gamecheck, refused while the game runs).

Read ops are used to work things out (the character's class and stats for "add 20 strength", the best base
for a runeword, the item a "remove" names, a min-max plan), all on the same Save folder.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pd2save import forge
from pd2save.gamedata import baserank
from pd2save.ops import Refused, SaveManager
from pd2save.tables import CLASSES as TABLE_CLASSES

from . import catalog
from .commands import CLASSES, check

_PLACE = {"inventory": "inventory", "stash": "stash", "cube": "cube", "shared stash": "shared:1"}
_STAT_KEYS = {"strength": "strength", "dexterity": "dexterity", "vitality": "vitality", "energy": "energy",
              "stat_points": "statpts", "skill_points": "newskills"}
_UNLOCK = {"nightmare": "nightmare", "hell": "hell", "all": "done"}


@dataclass
class Step:
    op: str
    args: dict
    line: str

    def key(self) -> tuple:
        """What two steps must share to be the same change (the eval's comparison)."""
        import json
        return self.op, json.dumps(self.args, sort_keys=True)


@dataclass
class Ask:
    question: str
    choices: list[str] = field(default_factory=list)


@dataclass
class Result:
    steps: list[Step] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)


class Resolver:
    def __init__(self, mgr: SaveManager, cat: catalog.Catalog | None = None):
        self.mgr = mgr
        self.t = mgr.tables
        self.cat = cat or catalog.Catalog(self.t)

    # ------------------------------------------------------------ helpers
    def characters(self) -> list[dict]:
        return self.mgr.run("list")["characters"]

    def _who(self, cmd: dict, selected: str | None) -> str | Ask:
        listed = self.characters()
        chars = [c["name"] for c in listed]
        said = cmd.get("character")
        if said:
            hit = catalog.character(said, listed)
            if isinstance(hit, str):
                return hit
            if isinstance(hit, list):
                return Ask(f"Which character did you mean by \"{said}\"?", hit)
            if selected and catalog.fold(said) in ("me", "my character", "this character", "him", "her"):
                return selected
            return Ask(f"There is no character called \"{said}\".", chars)
        if selected and selected in chars:
            return selected
        if len(chars) == 1:
            return chars[0]
        return Ask("Which character?", chars)

    def _summary(self, name: str) -> dict:
        return self.mgr.run("show", {"name": name, "section": "stats"})

    def _class_id(self, name: str) -> int:
        return CLASSES_IDX[self._summary(name)["summary"]["class"]]

    def _spelled(self, choices: list) -> list:
        """The choices whose whole name is in the player's words."""
        said = f" {getattr(self, '_said', '')} "
        return [c for c in choices if f" {catalog.fold(c.name)} " in said or
                (catalog.fold(c.name).startswith("the ") and f" {catalog.fold(c.name)[4:]} " in said)]

    def _in_request(self, text: str, kinds: tuple) -> list:
        """Entries whose name starts with the words of `text` and is written out in full in the request."""
        q = catalog.fold(text)
        if not q:
            return []
        es = [e for e in self.cat.entries if e.kind in kinds and catalog.fold(e.name).startswith(q)]
        return self._spelled(es)

    def _item(self, text: str) -> catalog.Entry | Ask:
        m = self.cat.find(text)
        if m.ok:
            return m.entry
        hit = self._spelled(m.choices) or self._in_request(text, ("unique", "set", "runeword", "item"))
        if len({e.name for e in hit}) == 1:
            m2 = self.cat.find(hit[0].name)
            if m2.ok:
                return m2.entry
        if m.choices:
            return Ask(f"\"{text}\" could be several items. Which one?", [e.label() for e in m.choices[:8]])
        return Ask(f"I don't know an item called \"{text}\".")

    def _runeword_spec(self, e: catalog.Entry, base_text: str | None, char_class: str | None,
                       slot: str | None, ethereal: bool | None, max_str: int | None,
                       merc_act: int | None = None, reach: int | None = None) -> tuple[dict, str] | Ask:
        """The forge spec of a runeword: the base the player named, else the best base for the class (the
        base ranking the Upgrades page uses, D872.1) that the wearer can use, on the runeword row made for
        that kind of base."""
        if base_text:
            bm = self.cat.base(base_text)
            if not bm.ok:
                hit = self._spelled(bm.choices) or self._in_request(base_text, ("item",))
                if len({e.name for e in hit}) == 1:
                    bm = self.cat.base(hit[0].name)
            if not bm.ok:
                return Ask(f"I don't know a base called \"{base_text}\" for {e.name}.",
                           [c.label() for c in bm.choices[:8]])
            code = bm.entry.code
        else:
            # only bases the character can hold (its strength); a shield for the left hand
            r = baserank.rank_bases(self.t, e.name, None, "auto", char_class, max_str, 10)
            groups = [g for g in r.get("groups", []) if g.get("ranked")]
            if not groups and reach and max_str is not None and reach > max_str:
                # none it can hold now: the best one its points to spend reach (_c_equip spends them, shown)
                r = baserank.rank_bases(self.t, e.name, None, "auto", char_class, reach, 10)
                groups = [g for g in r.get("groups", []) if g.get("ranked")]
            if not groups and max_str is not None:   # none it can hold: the best one (equip then says why not)
                r = baserank.rank_bases(self.t, e.name, None, "auto", char_class, None, 10)
                groups = [g for g in r.get("groups", []) if g.get("ranked")]
            if slot == "left hand":
                groups = [g for g in groups if g["kind"] != "weapons"] or groups
            codes = [b["code"] for g in groups for b in g["ranked"]
                     if merc_act is None or merc_can_use(self.t, merc_act, b["code"])]
            if not codes:
                return Ask(f"Which base should {e.name} be made in?")
            code = codes[0]
        rows = [x["id"] for x in forge.options(self.t, "runeword", "", base=code, limit=500)["results"]]
        rid = next((i for i in e.ids if i in rows), None)
        if rid is None:
            return Ask(f"{e.name} cannot be made in a {catalog.clean(self.t.item_name(code))}. Which base?")
        spec = {"quality": "runeword", "id": rid, "base": code}
        if ethereal:
            spec["ethereal"] = True
        return spec, f"{e.name} ({catalog.clean(self.t.item_name(code))}{', ethereal' if ethereal else ''})"

    def _spec(self, e: catalog.Entry, cmd: dict, char_class: str | None,
              max_str: int | None = None, merc_act: int | None = None,
              reach: int | None = None) -> tuple[str, object, str] | Ask:
        """("forge", spec, label) for a unique, set item or runeword; ("code", code, label) for a plain item."""
        eth = cmd.get("ethereal")
        if e.kind == "runeword":
            r = self._runeword_spec(e, cmd.get("base"), char_class, cmd.get("slot"), eth, max_str, merc_act, reach)
            return r if isinstance(r, Ask) else ("forge", r[0], r[1])
        if e.kind in ("unique", "set"):
            spec = {"quality": e.kind, "id": e.id}
            if eth:
                spec["ethereal"] = True
            return "forge", spec, f"{e.name}{' (ethereal)' if eth else ''}"
        return "code", e.code, e.name

    # ------------------------------------------------------------ commands
    def resolve(self, commands: list[dict], selected: str | None = None, request: str = "") -> Result:
        """`request`: the player's words, to choose among several names the one the request spells out in
        full ("colossus" written for "a botd in a colossus voulge")."""
        self._said = catalog.fold(request)
        out = Result()
        for cmd in commands:
            bad = check(cmd)
            if bad:
                out.asks.append(Ask(f"I could not read that request ({bad})."))
                continue
            try:
                r = getattr(self, "_c_" + cmd["do"])(cmd, selected)
            except Refused as e:
                r = Ask(str(e))
            for x in (r if isinstance(r, list) else [r]):
                (out.asks if isinstance(x, Ask) else out.steps).append(x)
        return out

    def _c_ask(self, cmd, selected):
        return Ask(cmd["question"])

    def _c_level(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        return Step("set_level", {"name": who, "level": cmd["level"], "grant_points": True},
                    f"{who}: level {cmd['level']} (with the stat and skill points of the new levels)")

    def _c_stats(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        want = {_STAT_KEYS[k]: v for k, v in cmd.items() if k in _STAT_KEYS}
        if not want:
            return Ask("Which stats, and to what?")
        if cmd.get("add"):
            have = self._summary(who)["stats"]
            want = {k: have.get(k, 0) + v for k, v in want.items()}
        words = {v: k.replace("_", " ") for k, v in _STAT_KEYS.items()}
        return Step("set_stats", {"name": who, **want},
                    f"{who}: " + ", ".join(f"{words[k]} {v}" for k, v in want.items()))

    def _c_skills(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        cid = self._class_id(who)
        skills, said = {}, []
        for s in cmd.get("skills", []):
            hit = self.cat.skill(s["skill"], cid)
            if hit is None:
                return Ask(f"{who} has no skill called \"{s['skill']}\".")
            if isinstance(hit, list):
                return Ask(f"\"{s['skill']}\" could be several skills. Which one?", [n for _, n in hit])
            skills[str(hit[0])] = s["points"]
            said.append(f"{hit[1]} {s['points']}")
        args = {"name": who}
        if "all_to" in cmd:
            args["all_to"] = cmd["all_to"]
            said.insert(0, f"every skill {cmd['all_to']}")
        if skills:
            args["skills"] = skills
        if len(args) == 1:
            return Ask("Which skills, and how many points?")
        return Step("set_skills", args, f"{who}: " + ", ".join(said))

    def _c_gold(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        args = {"name": who, **{k: cmd[k] for k in ("gold", "stash_gold") if k in cmd}}
        if len(args) == 1:
            return Ask("How much gold?")
        said = [f"gold {cmd['gold']:,}"] if "gold" in cmd else []
        said += [f"stash gold {cmd['stash_gold']:,} (shared by every character)"] if "stash_gold" in cmd else []
        return Step("set_gold", args, f"{who}: " + ", ".join(said))

    def _c_unlock(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        d = _UNLOCK[cmd["difficulty"]]
        what = "every difficulty finished" if d == "done" else f"{d} unlocked"
        return Step("set_progress", {"name": who, "difficulty": d}, f"{who}: {what}")

    def _per_diff(self, cmd, selected, op, flag, line):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        diffs = ["normal", "nightmare", "hell"] if cmd["difficulty"] == "all" else [cmd["difficulty"]]
        return [Step(op, {"name": who, "difficulty": d, flag: cmd[flag]}, f"{who}: {line(d)}") for d in diffs]

    def _c_quests(self, cmd, selected):
        return self._per_diff(cmd, selected, "set_quests", "done",
                              lambda d: f"every {d} quest {'done' if cmd['done'] else 'not done'}")

    def _c_waypoints(self, cmd, selected):
        return self._per_diff(cmd, selected, "set_waypoints", "on",
                              lambda d: f"every {d} waypoint {'on' if cmd['on'] else 'off'}")

    def _mend(self, cmd: dict) -> dict:
        """Names the model split or joined wrongly: item "colossus" + base "voulge" is the Colossus Voulge;
        item "grief phase blade" is Grief in a Phase Blade. Only when the name as written matches nothing."""
        item = cmd["item"]
        if self.cat.find(item).how not in ("none", "close"):
            return cmd
        if cmd.get("base"):
            joined = f"{item} {cmd['base']}"
            m = self.cat.find(joined)
            if m.ok and m.how in ("exact", "alias"):
                return {k: v for k, v in dict(cmd, item=joined).items() if k != "base"}
        words = item.split()
        for i in range(len(words) - 1, 0, -1):
            head, tail = " ".join(words[:i]), " ".join(words[i:])
            m = self.cat.find(head, ("runeword",))
            if m.ok and m.how in ("exact", "alias") and self.cat.base(tail).ok and not cmd.get("base"):
                return dict(cmd, item=head, base=tail)
        return cmd

    def _two_items(self, cmd: dict):
        """"wear a griffons and a tal ammy" written as item "griffons", base "tal ammy": when the base is no
        base but an item of its own, they are two items."""
        b = cmd.get("base")
        if not b or self.cat.base(b).ok:
            return None
        m = self.cat.find(b)
        if not (m.ok and m.entry.kind in ("unique", "set", "runeword")):
            return None
        first = {k: v for k, v in cmd.items() if k != "base"}
        return [first, dict(first, item=b)]

    def _c_give(self, cmd, selected):
        two = self._two_items(cmd)
        if two:
            return [x for c in two for x in _flat(self._c_give(c, selected))]
        cmd = self._mend(cmd)
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        e = self._item(cmd["item"])
        if isinstance(e, Ask):
            return e
        where = cmd.get("where", "inventory")
        owner = "shared" if where == "shared stash" else who
        cls = self._summary(who)["summary"]["class"]
        s = self._spec(e, cmd, cls)
        if isinstance(s, Ask):
            return s
        kind, what, label = s
        n = cmd.get("count", 1)
        place = "the shared stash" if owner == "shared" else f"{who}'s {where}"
        if kind == "forge":
            if n > 1:
                return [Step("forge_item", {"owner": owner, "spec": what, "where": _PLACE[where]},
                             f"Make {label} (perfect rolls) in {place}" + f" ({i + 1} of {n})") for i in range(n)]
            return Step("forge_item", {"owner": owner, "spec": what, "where": _PLACE[where]},
                        f"Make {label} (perfect rolls) in {place}")
        args = {"owner": owner, "code": what, "where": _PLACE[where], "count": n}
        if cmd.get("sockets"):
            args["sockets"] = cmd["sockets"]
        if cmd.get("ethereal"):
            args["ethereal"] = True
        extra = (f", {cmd['sockets']} sockets" if cmd.get("sockets") else "") + (", ethereal" if cmd.get("ethereal") else "")
        return Step("item_add", args, f"Add {n} x {label}{extra} to {place}")

    def _c_equip(self, cmd, selected):
        two = self._two_items(cmd)
        if two:
            return [x for c in two for x in _flat(self._c_equip(c, selected))]
        cmd = self._mend(cmd)
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        e = self._item(cmd["item"])
        if isinstance(e, Ask):
            return e
        merc = bool(cmd.get("merc"))
        # A mercenary's runeword base is ranked for no class and no strength (those are the character's).
        sm = self._summary(who)
        cls = None if merc else sm["summary"]["class"]
        act = None
        if merc:
            mi = self.mgr.run("show", {"name": who, "section": "mercenary"})["mercenary"]
            if not mi.get("present"):
                return Ask(f"{who} has no mercenary.")
            act = mi.get("act")
        st = sm["stats"]
        pts = int(st.get("statpts") or 0)
        s = self._spec(e, cmd, cls, None if merc else st.get("strength"), act,
                       None if merc else (st.get("strength") or 0) + pts)
        if isinstance(s, Ask):
            return s
        kind, what, label = s
        args = {"name": who, ("forge" if kind == "forge" else "code"): what}
        if kind == "code" and cmd.get("ethereal"):
            args["ethereal"] = True
        if cmd.get("slot") and not merc:
            args["slot"] = cmd["slot"]
        whom = f"{who}'s mercenary" if merc else who
        made = " (new, perfect rolls)" if kind == "forge" else " (new)"
        return Step("merc_equip" if merc else "equip_item", args,
                    f"Put {label}{made} on {whom}" + (f" ({cmd['slot']})" if args.get("slot") else "")
                    + "; what was there goes to the inventory")

    def _c_remove(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        hits = self.mgr.run("find", {"query": catalog.fold(cmd["item"])[:60], "limit": 50})["results"]
        mine = [h for h in hits if h.get("owner") == who and not h.get("socketed_in")]
        if not mine:
            return Ask(f"{who} has no item matching \"{cmd['item']}\".")
        if len({h["name"] for h in mine}) == 1:   # "remove a ber rune" with three alike: any one of them
            mine = mine[:1]
        if len(mine) > 1:
            return Ask(f"{who} has {len(mine)} items matching \"{cmd['item']}\". Which one?",
                       [f"{h['name']} ({h['container']}{', ' + h['slot'] if h.get('slot') else ''})" for h in mine[:8]])
        h = mine[0]
        return Step("item_remove", {"owner": who, "key": h["key"]},
                    f"Delete {h['name']} from {who}'s {h['container']} (a backup is kept)")

    def _c_merc(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        args = {"name": who, **{k: cmd[k] for k in ("level", "revive") if k in cmd}}
        if len(args) == 1:
            return Ask("What should change on the mercenary (level, revive)?")
        said = ([f"level {cmd['level']}"] if "level" in cmd else []) + (["revived"] if cmd.get("revive") else [])
        return Step("set_mercenary", args, f"{who}'s mercenary: " + ", ".join(said))

    def _c_minmax(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        plan = self.mgr.run("minmax_plan", {"name": who, "merc": cmd.get("merc", True), "goal": "mapping"})
        apply = plan.get("apply")
        if not apply or not apply.get("args", {}).get("steps"):
            return Ask(f"{who}'s items are already as good as the min-max planner can make them.")
        n = len(apply["args"]["steps"])
        return Step("minmax_apply", apply["args"],
                    f"{who}: min-max {n} item{'s' if n != 1 else ''} (perfect rolls, best corruptions and "
                    f"sockets{', mercenary included' if cmd.get('merc', True) else ''})")

    def _c_new_character(self, cmd, selected):
        lvl = cmd.get("level", 1)
        return Step("new_character", {"name": cmd["name"], "char_class": cmd["class"], "level": lvl},
                    f"New {cmd['class']} called {cmd['name']}, level {lvl}")


def _flat(r):
    return r if isinstance(r, list) else [r]


def merc_can_use(t, act: int, code: str) -> bool:
    """Can a mercenary of `act` wear a base of this code (pd2save.merc's gear rules: armour slots, its act's
    weapon types, two-handed or not, class items)."""
    from pd2save import merc as mercmod
    rule = mercmod.GEAR_RULES.get(act)
    d = t.item(code)
    if rule is None or d is None:
        return False
    cls = (t.type_row.get(d.type, {}).get("Class", "") or "").strip()
    if cls and cls not in rule["classes"]:
        return False
    if any(t.is_type(code, ty) for ty in mercmod.ARMOR_SLOTS):
        return True
    if any(t.is_type(code, ty) for ty in rule["weapon"]):
        return not d.twohanded or rule["two_handed"]
    return any(t.is_type(code, ty) for ty in rule["left"])


# The game's class ids (pd2save.tables.CLASSES, CharStats.txt order); the command list names the same seven.
CLASSES_IDX = {c: i for i, c in enumerate(TABLE_CLASSES)}
assert set(CLASSES_IDX) == set(CLASSES)
