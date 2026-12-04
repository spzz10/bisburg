"""The treasure class explorer (Forge #1110, D1110.1): every treasure class of the installed build's TreasureClassEx.txt
and every automatic "<type><level>" class one of them names, with what it drops and who drops it.

Nothing here is a drop rule of its own. The classes, their entries, NoDrop for more players, the negative picks, the
most items a class can drop and the quality ratios' effect are `drops`' (the drop calculator's `_Data`, `_nodrop`,
`nodrop_count`, `_Calc.seq`, `_Calc.max_items`, `ratio_factor`); which class a kill drops is `drops.class_name`,
`drops.no_upgrade`, `drops.moves_up` and `_Data.upgrade`, the same functions `drop_chance` uses, over the drop finder's
own sources and where they spawn (`dropfinder._index`) and its item pages' slugs. Brain entries:
treasure-class-picks-stack-and-ratios, treasure-class-drop-unpatched, treasure-class-loading-and-automatic-classes,
monster-treasure-class-by-kind, treasure-class-quality-roll-and-itemratio-row.

Tables only; never opens a save file.
"""

from __future__ import annotations

from ..tables import Tables
from .common import DIFFICULTIES, num
from . import areadrops as AD
from . import dropfinder as F
from .brain_values import VALUES as _BRAIN
from . import drops as D
from .drops import (LEVEL_BONUS, MAX_ITEMS, _Calc, _Target, _data, _item_name, _nodrop, class_name, moves_up,
                    no_upgrade, nodrop_count, ratio_factor)

MAX_PLAYERS = 8
# The stock chest's class (D1116.2, brain chest-drops-pd2-area-level-and-br-arena-chests): the act's first and last
# areas (Levels Ids), the name D2Common's table load formats per act, difficulty and third.
ACT_FIRST_LAST = _BRAIN["chest-drops-pd2-area-level-and-br-arena-chests"]["act_first_last_areas"]
CHEST_NAME = "Act {act}{diff} Chest {abc}"
CHEST_DIFF = ("", " (N)", " (H)")
# Chests and objects that drop a treasure class PD2's object code names (D1116.2), build d966904eb5022c2e, as the
# brain entries read them: kind, how the class is named ("loaded_index": an index of the game's loaded classes,
# else a TreasureClassEx row counted from Gold, plus the difficulty when the name is three), (index or row,
# expected row name or names: a table that moved its rows gets no line), what it is, Levels Ids, difficulties
# (the row's own when there is one per difficulty, else these, or "areas": the areas'; None: not read).
_LUCION = _BRAIN["object-lucion-chest-drops-its-own-treasure-classes"]
_LUCION_LEVELS, _LUCION_DIFFS = tuple(_LUCION["levels"]), tuple(_LUCION["difficulties"])
OBJECT_ROWS = (
    # object-battle-royale-chest (D560.1): operate 74, Objects.txt 588, in every difficulty
    ("chest", "loaded_index", (1172, "Smith"), "the BR chest (Objects.txt 588), opened", (166,), (0, 1, 2)),
    # chest-drops-pd2-area-level-and-br-arena-chests: BR Arena (166) during map event 61
    ("chest", "chest", (941, ("BR Arena Chests N", "BR Arena Chests NM", "BR Arena Chests H")),
     "a sparkly chest (Objects.txt 397) in the BR Arena during its map event (61): 3 to 5 items", (166,), "areas"),
    ("chest", "chest", (944, ("BR Arena Bodies N", "BR Arena Bodies NM", "BR Arena Bodies H")),
     "a chest or a corpse in the BR Arena during its map event (61): 1 item", (166,), "areas"),
    # object-lucion-chest-drops-its-own-treasure-classes: operate 4 on Objects.txt 623, in Lucion Vault, Hell (D1134.1)
    ("chest", "chest", (1037, "LucionChestLow"), "Lucion's chest (Objects.txt 623), opened", _LUCION_LEVELS, _LUCION_DIFFS),
    ("chest", "chest", (1038, "LucionChestHigh"), "Lucion's chest (Objects.txt 623), opened", _LUCION_LEVELS, _LUCION_DIFFS),
)
RATIOS = ("unique", "set", "rare", "magic")
SOURCE_KINDS = ("normal", "champion", "unique", "quest")   # a kill's kinds; the finder ranks the first three


class _Explorer:
    def __init__(self, t: Tables):
        d = _data(t)
        ix = F._index(t)
        self.d, self.ix = d, ix
        # the drop finder's item pages: a base, rune or other item by its code, a unique or set item by its row
        by_code, by_row = {}, {}
        for e in ix.items:
            if e["kind"] in ("rune", "base", "other"):
                by_code.setdefault(e["code"], e)
            elif "row" in e:
                by_row[(e["kind"], e["row"])] = e
        self.by_code, self.by_row = by_code, by_row

        # the classes: every TreasureClassEx row in order, then the automatic classes they name (first named first)
        order = list(d.tc_order)
        seen = {tc.name for tc in order}
        for tc in d.tc_order:
            for _p, ent in tc.entries:
                if ent[0] == "tc" and ent[1] not in seen:
                    sub = d.tc(ent[1])
                    if sub is not None:
                        seen.add(sub.name)
                        order.append(sub)
        rows = [{"name": tc.name, "_tc": tc} for tc in order]
        F._unique_slugs(rows, lambda e: f"row {e['_tc'].idx}")
        self.slug = {e["_tc"].name: e["slug"] for e in rows}
        self.order = order
        calc = _Calc(d, _Target("tc", name="", tc=""), 0, 0, 1, False)
        self.classes = [self._class(tc, calc) for tc in order]
        self.by_name = {c["name"]: c for c in self.classes}
        for c in self.classes:     # the classes that name it
            for e in c["entries"]:
                if e["kind"] == "tc" and e["name"] in self.by_name:
                    parents = self.by_name[e["name"]]["parents"]
                    if c["slug"] not in parents:
                        parents.append(c["slug"])
        self._used()
        self._rules()

    # --- one class ---------------------------------------------------------------------------
    def _entry(self, prob: int, ent: tuple) -> dict:
        t = self.d.t
        if ent[0] == "tc":
            return {"kind": "tc", "name": ent[1], "slug": self.slug.get(ent[1]), "weight": prob}
        code, forced = ent[1], ent[2]
        if forced is None:
            e = self.by_code.get(code)
            out = {"kind": "item", "name": e["name"] if e else _item_name(t, code), "code": code, "weight": prob}
            if e:
                out["slug"], out["item_kind"] = e["slug"], e["kind"]
            return out
        kind = "unique" if forced[0] == "u" else "set"
        e = self.by_row.get((kind, forced[1]))
        rows = self.d.unique_rows if kind == "unique" else self.d.set_rows
        key = rows[forced[1]].get("index", "").strip()
        out = {"kind": kind, "name": e["name"] if e else key, "code": code, "base": _item_name(t, code), "weight": prob}
        if e:
            out["slug"] = e["slug"]
        return out

    def _class(self, tc, calc) -> dict:
        total = sum(p for p, _ in tc.entries)
        out = {"name": tc.name, "slug": self.slug[tc.name], "row": tc.idx if tc.idx >= 0 else None,
               "auto": tc.idx < 0, "group": tc.group, "level": tc.level, "picks": tc.picks, "total": total,
               "nodrop": tc.nodrop if tc.picks > 0 else 0,
               "ratios": {k: v for k, v in zip(RATIOS, tc.ratios)},
               "factors": {k: _factor(v) for k, v in zip(RATIOS, tc.ratios) if v},
               "entries": [self._entry(p, e) for p, e in tc.entries], "parents": [], "used": {}}
        try:
            out["max_items"] = calc.max_items(tc)
        except ValueError:
            out["max_items"] = None
        if tc.picks > 0:
            # one pick: an entry's weight over the entries' and NoDrop's; NoDrop for the players it counts, n = 1..8
            out["nodrop_n"] = [_nodrop(tc.nodrop, total, n) for n in range(1, MAX_PLAYERS + 1)]
        else:
            # negative picks: the entries in order, as many times as their weight, until -Picks are taken (no NoDrop)
            ids = {id(e): i for i, (_p, e) in enumerate(tc.entries)}
            takes = [0] * len(tc.entries)
            for ent in _Calc.seq(tc):
                takes[ids[id(ent)]] += 1
            for e, n in zip(out["entries"], takes):
                e["takes"] = n
        return out

    # --- who drops it ------------------------------------------------------------------------
    def _add(self, used: dict, base: str, diff: int, ref: dict, area: dict | None) -> None:
        c = self.by_name.get(used)
        if c is None:
            return
        rows = c["used"].setdefault(DIFFICULTIES[diff], [])
        base_slug = self.slug[base]
        key = (ref["source"], ref["as"], base_slug)
        for r in rows:
            if (r["source"], r["as"], r.get("from", c["slug"])) == key:
                break
        else:
            r = dict(ref, areas=[])
            if base != used:
                r["from"] = base_slug
            rows.append(r)
        if area is not None and all(a[0] != area["id"] for a in r["areas"]):
            r["areas"].append([area["id"], area["level"]])   # Levels.txt Id, the area level in that difficulty
            self.area_names.setdefault(area["id"], area["name"])

    def _used(self) -> None:
        d, ix = self.d, self.ix
        self.by_source: dict = {}
        self.area_names: dict = {}
        self.sources = {e["slug"]: {"name": e["name"] + (f" ({e['tag']})" if e.get("tag") else ""), "kind": e["kind"]}
                        for e in ix.sources}
        for e in ix.sources:
            src = ix.rows[e["slug"]]
            mon = src.row if src.kind == "monster" else d.mon_by_id.get(src.row.get("Class", "").strip().lower())
            boss = no_upgrade(mon)
            for diff in range(3):
                dname = DIFFICULTIES[diff]
                if e["kind"] == "monster":
                    places = [(a, a["kinds"] + (["quest"] if class_name(d, "monster", src.row, diff, "quest") else []))
                              for a in (e.get("areas") or {}).get(dname) or []]
                elif e["kind"] == "superunique":
                    places = [(a, ["unique"]) for a in (e.get("areas") or {}).get(dname) or []] or [(None, ["unique"])]
                else:
                    places = [(None, ["normal", "quest"])]
                for a, kinds in places:
                    for k in kinds:
                        if src.kind == "superunique":
                            base = class_name(d, "superunique", src.row, diff)
                        else:
                            base = class_name(d, "monster", src.row, diff, k)
                        tc = d.tc(base) if base else None
                        if tc is None:
                            continue
                        ref = {"source": e["slug"], "as": k}
                        used = tc
                        if moves_up(d, tc, diff, boss):
                            if a is None:   # where it stands is not known: its level and so its class neither
                                ref = dict(ref, by_level=True)
                            else:
                                lvl = a["level"] + LEVEL_BONUS["superunique" if src.kind == "superunique" else k]
                                used = d.upgrade(tc, lvl)
                        self._add(used.name, tc.name, diff, ref, a)
                        got = self.by_source.setdefault(e["slug"], {}).setdefault(dname, [])
                        pair = [self.slug[used.name], k]
                        if pair not in got:
                            got.append(pair)

    # --- ProjectDiablo.dll's rules, chests and objects (D1116.1-D1116.3) --------------------------
    def _rule(self, tc, kind: str, rule: str, what: str, drops: bool = True, sources=(), where: str = "",
              areas=(), diffs=None, rolls=()) -> None:
        """File `tc` (a drops._TC) under a rule: kind "dll", "chest" or "object"; drops False: the rule reads only
        the class's Unique and Set columns as the chance of its own roll, nothing of its entries drops; `rolls`: the
        item codes that roll gives (for the drop finder's item pages, D1133.1)."""
        c = self.by_name.get(tc.name) if tc is not None else None
        if c is None:
            return
        for code in rolls:
            got_codes = self.roll_codes.setdefault(c["slug"], [])
            if code not in got_codes:
                got_codes.append(code)
        r = {"kind": kind, "rule": rule, "what": what, "drops": drops}
        if where:
            r["where"] = where
        if areas:
            r["areas"] = list(dict.fromkeys(areas))
            for lid in r["areas"]:
                lrow = self.d.level_by_id.get(lid)
                if lrow is not None:
                    self.area_names.setdefault(lid, D._area_label(self.d.t, lrow))
        if diffs is not None:
            r["difficulties"] = [DIFFICULTIES[k] for k in sorted(set(diffs))]
        rules = c.setdefault("rules", [])
        for got in rules:     # one line per rule: the monsters that share it (the invaders, the Ancients) together
            if {k: v for k, v in got.items() if k != "sources"} == r:
                break
        else:
            got = r
            rules.append(r)
        if sources:
            got["sources"] = list(dict.fromkeys(got.get("sources", []) + list(sources)))

    def _area_diffs(self, lids) -> list:
        """The difficulties the areas open in (areapages: a map level and Pandemonium only in Hell)."""
        got = set()
        for lid in lids:
            lrow = self.d.level_by_id.get(lid)
            if lrow is not None:
                got.update(AD.AP._diffs(lrow))
        return sorted(got)

    def _rules(self) -> None:
        d, ix, t = self.d, self.ix, self.d.t
        # the drop finder's sources by MonStats class: a monster, or a super unique of that class
        by_cls: dict = {}
        for e in ix.sources:
            src = ix.rows[e["slug"]]
            mon = src.row if src.kind == "monster" else d.mon_by_id.get(src.row.get("Class", "").strip().lower())
            cls = d.mon_class.get(id(mon)) if mon is not None else None
            if cls is not None:
                by_cls.setdefault(cls, []).append(e)
        self.roll_codes: dict = {}     # class slug -> item codes a roll of PD2's reads the class for (D1133.1)
        hell = [2]      # map levels open only in Hell (dropfinder.HELL_ONLY's note, areapages._diffs)

        def monsters(classes):
            """(source slugs, their maps' Levels Ids) of MonStats classes whose row is the Id the rule expects."""
            slugs, maps = [], []
            for c, want in classes:
                if c < len(d.mon_rows) and d.mon_rows[c].get("Id", "").strip() == want:
                    for e in by_cls.get(c, ()):
                        slugs.append(e["slug"])
                        maps += [m["id"] for m in e.get("maps") or ()]
            return slugs, maps

        # PD2's own per-kill rolls (drops.PD2_ROLLS, _pd2_roll): the row's Unique and Set are the roll's 1 in N
        for code, first, per_diff, name, cond in D.PD2_ROLLS:
            if first >= len(d.tc_order) or d.tc_order[first].name != name:
                continue
            what = f"PD2's own roll for {_item_name(t, code)} on every monster kill"
            if cond:
                what += f" ({D.COND_TEXT[cond]})"
            for k in (range(3) if per_diff else (None,)):
                self._rule(d.tc_order[first + (k or 0)], "dll", "roll", what, drops=False,
                           where="the corrupted zone" if cond == "corrupted" else "",
                           areas=D.PANDEMONIUM if cond == "pandemonium" else (),
                           diffs=None if k is None else [k], rolls=[code])
        # the map branch's rolls (drop_chance: UBER_KEYS, UNIQUE_MAP_ROW / UNIQUE_MAP_BOSS_ROW, CORRUPTED_T1_ROW)
        for tier, (code, idx, name) in sorted(D.UBER_KEYS.items()):
            self._rule(D._row(d, idx, name), "dll", "map_roll", f"PD2's own roll for {_item_name(t, code)} on "
                       f"a kill in a tier {tier} map", drops=False, where=f"tier {tier} maps", diffs=hell,
                       rolls=[code])
        self._rule(D._row(d, *D.UNIQUE_MAP_ROW), "dll", "map_roll", "PD2's own roll for a unique map (one of "
                   f"{len(D.UNIQUE_MAP_CODES)}) on a kill in a map", drops=False, where="maps", diffs=hell,
                   rolls=D.UNIQUE_MAP_CODES)
        boss_slugs, boss_maps = monsters([r for k in ("a", "b", "c", "d") for r in D.MAP_BOSSES[k]])
        self._rule(D._row(d, *D.UNIQUE_MAP_BOSS_ROW), "dll", "map_roll", "PD2's own roll for a unique map (one "
                   f"of {len(D.UNIQUE_MAP_CODES)}) on a map boss's kill", drops=False, sources=boss_slugs,
                   areas=boss_maps, diffs=hell, rolls=D.UNIQUE_MAP_CODES)
        self._rule(D._row(d, *D.CORRUPTED_T1_ROW), "dll", "map_roll", "PD2's own roll for a tier 1 map (one of "
                   f"{len(D.T1_MAP_CODES)}) on a kill in the corrupted zone", drops=False, where="the corrupted zone",
                   rolls=sorted(set(D.T1_MAP_CODES.values())))
        # a map's modifiers: one more drop of the row (drop_chance's MAP_MOD_DROPS, not moved up by level)
        for sid, sname, ridx, rname in D.MAP_MOD_DROPS:
            if D._stat_ok(d, sid, sname):
                self._rule(D._row(d, ridx, rname), "dll", "map_mod", f"a map modifier ({sname}): its value in % "
                           "is the chance of one more drop of this class on a monster's kill (not a minion's)",
                           where=f"maps with {sname}", diffs=hell)
        # the dungeon bosses' delayed drops (DUNGEON_BOSS_DELAYED, D303.1)
        for k, (n, idx, name) in sorted(D.DUNGEON_BOSS_DELAYED.items()):
            slugs, maps = monsters(D.MAP_BOSSES[k])
            self._rule(D._row(d, idx, name), "dll", "delayed", f"{n} delayed items of this class "
                       f"({D.DELAYED_PER_CALL} a call, MF 0, at the boss's level), from the dungeon's "
                       f"{'final' if k == 'd' else 'first'} boss", sources=slugs, areas=maps, diffs=hell)
        # death scripts (DEATH_SCRIPTS, D302.1): the effects that drop a treasure class
        for cls, sc in sorted(D.DEATH_SCRIPTS.items()):
            slugs, maps = monsters([(cls, sc["id"])])
            for eff in sc["effects"]:
                kind = eff[0]
                if kind == "tcs":
                    for _sh, rows in eff[2]:
                        for idx, name in rows:
                            self._rule(D._row(d, idx, name), "dll", "death_script", f"its death script: {eff[1]}, "
                                       "one item of this class (the killer's MF)", sources=slugs, areas=maps,
                                       diffs=hell)
                elif kind == "tier_tcs":
                    for i, (idx, name) in enumerate(eff[3]):
                        counts = ", ".join(f"{v[i]} in a tier {tier} map" for tier, v in sorted(eff[2].items()))
                        self._rule(D._row(d, idx, name), "dll", "death_script", f"its death script, first kill: "
                                   f"{eff[1]} ({counts})", sources=slugs, areas=maps, diffs=hell)
                elif kind == "delayed":
                    tc = d.tcs.get(d.mon_rows[cls].get(eff[2], "").strip())
                    if tc is not None and tc.idx >= 0:
                        self._rule(tc, "dll", "death_script", f"its death script: {eff[1]} delayed items of its "
                                   f"{eff[2]} ({D.DELAYED_PER_CALL} a call, MF 0) on every difficulty",
                                   sources=slugs, areas=maps, diffs=hell if maps else None)
                elif kind == "delayed_count":
                    self._rule(D._row(d, *eff[2]), "dll", "death_script", f"its death script: {eff[1]} "
                               f"({D.DELAYED_PER_CALL} a call, MF 0, at its own level)", sources=slugs,
                               areas=maps, diffs=hell)
                elif kind == "reward":
                    (idx, name), (base, span), (lid, lname) = eff[2], eff[3], eff[4]
                    lrow = d.level_by_id.get(lid)
                    if lrow is None or lrow.get("Name", "").strip() != lname:
                        continue
                    self._rule(D._row(d, idx, name), "dll", "uber_reward", f"the Uber Ancients' reward: "
                               f"{base}-{base + span - 1} items of this class ({D.DELAYED_PER_CALL} a call, MF 0, "
                               "the arena's area level) when the last of the three dies", sources=slugs,
                               areas=[lid], diffs=self._area_diffs([lid]))
        self._objects()

    def _chest_class(self, r: dict, diff: int) -> str | None:
        """The stock chest's class in Levels row `r` (D1116.2): the act's thirds of its first and last areas' stock
        monster levels, at the area's own level (no map bonus, not the corrupted zone)."""
        d = self.d
        act = num(r.get("Act", ""))     # a blank cell is 0, Act 1
        if not 0 <= act < len(ACT_FIRST_LAST):
            return None
        ends = [d.level_by_id.get(lid) for lid in ACT_FIRST_LAST[act]]
        if None in ends:
            return None
        first, last = (D._area_level(e, diff) for e in ends)
        third = (abs(last - first) + 1) // 3
        lvl = D._area_level(r, diff)
        abc = "A" if lvl < first + third else "C" if lvl >= first + 2 * third else "B"
        return CHEST_NAME.format(act=act + 1, diff=CHEST_DIFF[diff], abc=abc)

    def _objects(self) -> None:
        """Chests and objects: the stock chest's class by act and level, and the classes PD2's object code names
        (OBJECT_ROWS)."""
        d = self.d
        by_class: dict = {}
        for r in d.levels:
            lid = num(r.get("Id", ""))
            for diff in AD.AP._diffs(r):
                name = self._chest_class(r, diff)
                if name and d.tc(name) is not None:
                    by_class.setdefault((name, diff), []).append(lid)
        for (name, diff), lids in by_class.items():
            self._rule(d.tc(name), "chest", "act_chest", "a chest, barrel, urn, corpse or other object that drops "
                       "by its area: the act's chest class by the area's level, A, B or C by thirds of the act's "
                       "range", areas=lids, diffs=[diff])
        before = 1 + 32 * len(d.auto_types)   # classes the game makes before the file's rows (D560.1)
        for kind, rule, (at, name), what, areas, diffs in OBJECT_ROWS:
            for k in (range(3) if isinstance(name, tuple) else (None,)):
                idx = at - before if rule == "loaded_index" else at + (k or 0)
                want = name[k] if k is not None else name
                lids = list(areas)
                ds = [k] if k is not None else (self._area_diffs(lids) if diffs == "areas" else diffs)
                self._rule(D._row(d, idx, want), kind, rule if rule != "loaded_index" else "object", what,
                           areas=lids, diffs=ds)

    # --- the drop finder's pages ---------------------------------------------------------------
    def links(self, t: Tables) -> dict:
        """For the drop finder's item, monster and area pages ("from treasure class X"): item slug -> the classes that
        name it and the automatic classes its base is in; source slug -> difficulty -> [class slug, kind]; area slug ->
        difficulty -> class slugs its monsters drop."""
        items: dict = {}
        for c in self.classes:
            for e in c["entries"]:
                if e["kind"] == "tc" or not e.get("slug"):
                    continue
                key = "auto" if c["auto"] else "named"
                lst = items.setdefault(e["slug"], {}).setdefault(key, [])
                if c["slug"] not in lst:
                    lst.append(c["slug"])
            if c["auto"]:   # a unique or set item comes from its base's automatic classes
                for e in c["entries"]:
                    for it in self._of_base.get(e.get("code"), ()):
                        lst = items.setdefault(it, {}).setdefault("auto", [])
                        if c["slug"] not in lst:
                            lst.append(c["slug"])
        area_slug = {a["id"]: a["slug"] for a in AD.links(t)}
        areas: dict = {}
        for c in self.classes:
            for dname, refs in c["used"].items():
                for r in refs:
                    for a in r["areas"]:
                        s = area_slug.get(a[0])
                        if s:
                            lst = areas.setdefault(s, {}).setdefault(dname, [])
                            if c["slug"] not in lst:
                                lst.append(c["slug"])
        names = {c["slug"]: c["name"] for c in self.classes}
        return {"items": items, "sources": self.by_source, "areas": areas, "names": names,
                "rules": self._rule_links(area_slug)}

    def _rule_links(self, area_slug: dict) -> dict:
        """The same pages' rules, chests and objects (D1133.1), from the classes' `rules` (D1116.1, D1116.2): item
        slug -> [class slug, rule] of PD2's rolls for that item; source slug -> difficulty -> [class slug, rule] of
        the rules bound to it; area slug -> difficulty -> [class slug, rule] of the chests and objects there and the
        rules bound to its monsters there. A rule of no difficulty listed (Lucion's chest; a death script off maps)
        counts in every difficulty its area or source has, so in all three."""
        items: dict = {}
        sources: dict = {}
        areas: dict = {}

        def put(tree: dict, key: str, diff: str, pair: list) -> None:
            lst = tree.setdefault(key, {}).setdefault(diff, [])
            if pair not in lst:
                lst.append(pair)

        for c in self.classes:
            for r in c.get("rules", ()):
                pair = [c["slug"], r["rule"]]
                diffs = r.get("difficulties") or list(DIFFICULTIES)
                for s in r.get("sources", ()):
                    for dname in diffs:
                        put(sources, s, dname, pair)
                for lid in r.get("areas", ()):
                    s = area_slug.get(lid)
                    if s:
                        for dname in diffs:
                            put(areas, s, dname, pair)
            for code in self.roll_codes.get(c["slug"], ()):
                e = self.by_code.get(code)
                if e is not None:
                    pair = [c["slug"], "roll"]
                    lst = items.setdefault(e["slug"], [])
                    if pair not in lst:
                        lst.append(pair)
        return {"items": items, "sources": sources, "areas": areas}

    @property
    def _of_base(self) -> dict:
        got = self.__dict__.get("_base_items")
        if got is None:
            got = self.__dict__["_base_items"] = {}
            for e in self.ix.items:
                if e["kind"] in ("unique", "set"):
                    got.setdefault(e["code"], []).append(e["slug"])
        return got


def _factor(v: int):
    f = ratio_factor(v)
    return None if f is None else float(f"{float(f):.3g}")


def _explorer(t: Tables) -> _Explorer:
    d = _data(t)
    ex = d.__dict__.get("_tc_explorer")
    if ex is None:
        ex = d.__dict__["_tc_explorer"] = _Explorer(d.t)
    return ex


def index(t: Tables) -> dict:
    """Every class with its entries, NoDrop by players, ratios and who drops it (the `tc_index` read op)."""
    ex = _explorer(t)
    area_slug = {a["id"]: a["slug"] for a in AD.links(t)}
    return {"classes": ex.classes, "difficulties": list(DIFFICULTIES), "max_items": MAX_ITEMS,
            # /players p alone (party 1): the n NoDrop counts (drops.nodrop_count)
            "solo": {str(p): nodrop_count(p, 1) for p in range(1, MAX_PLAYERS + 1)},
            "sources": ex.sources,
            "areas": {str(k): {"name": v, **({"slug": area_slug[k]} if k in area_slug else {})}
                      for k, v in sorted(ex.area_names.items())}}


def links(t: Tables) -> dict:
    """The drop finder's "from treasure class X" links (in the `drop_index` answer, D1110.4)."""
    return _explorer(t).links(t)
