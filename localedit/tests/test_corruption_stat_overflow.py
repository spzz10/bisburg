"""A corruption or desecration whose stats do not fit in the item's save beside the item's own (Lightsabre already has Ignore
Target's Defense, a one-bit stat) is not offered, and asking for it is refused in plain words, with nothing
written. An outcome whose roll fits only at part of its range is offered over that part: a roll left out takes the
best value that fits, and a value asked outside it is refused, not cut."""

from __future__ import annotations

import unittest

from localedit.resolve import left_out
from pd2save import forge
from pd2save.items import ITEM_VERSION, _widths, column_set
from pd2save.ops import Refused

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

# (unique, the corruption mod it already has the stat of)
BLOCKED = [("Lightsabre", "ignore-ac"), ("Tyrael's Might", "nofreeze")]


@unittest.skipIf(NO_DATA, NO_DATA)
class CorruptionStatOverflow(Sandbox):
    def spec(self, name: str) -> dict:
        ids = [
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("index", "").strip() == name
            and r.get("enabled", "").strip() == "1"
        ]
        if not ids:
            self.skipTest(f"no enabled {name} row")
        return {"quality": "unique", "id": ids[0]}

    def outcome(self, outs: list, mod: str) -> dict:
        hit = next((o for o in outs if mod in (o.get("mods") or ())), None)
        if hit is None:
            self.skipTest(f"no corruption with {mod}")
        return hit

    def stat_name(self, mod: str) -> str:
        return TABLES.properties[mod]["stat1"].strip()

    def preview(self, spec: dict) -> dict:
        return self.mgr.run("forge_preview", {"spec": spec})

    def forge(self, spec: dict) -> dict:
        """The spec's item made in the character's stash: the arguments that name it."""
        had = {i["key"] for i in self.mgr.run("items", {"owner": self.name})["items"]}
        self.mgr.run("forge_item", {"owner": self.name, "spec": spec, "where": "stash"})
        new = [
            i["key"]
            for i in self.mgr.run("items", {"owner": self.name})["items"]
            if i["key"] not in had
        ]
        self.assertEqual(len(new), 1)
        return {"owner": self.name, "key": new[0]}

    def refused(self, mod: str, op: str, args: dict) -> None:
        with self.assertRaises(Refused) as e:
            self.mgr.run(op, args)
        self.assertIn("cannot be added", str(e.exception))
        self.assertNotIn(self.stat_name(mod), str(e.exception))

    def test_a_stat_the_item_holds_is_not_offered_and_refused(self):
        for name, mod in BLOCKED:
            with self.subTest(name):
                spec = self.spec(name)
                o = self.outcome(self.preview(spec)["corruptions"], mod)
                self.assertEqual((o["forgeable"], o["blocked"]), (False, True))
                self.assertNotIn(self.stat_name(mod), o["result"])
                self.refused(
                    mod, "forge_preview", {"spec": dict(spec, corruption=o["id"])}
                )
                item = self.forge(spec)
                opts = self.mgr.run("item_edit_preview", {**item, "changes": {}})
                e = self.outcome(opts["options"]["corruptions"], mod)
                self.assertEqual((e["forgeable"], e["blocked"]), (False, True))
                path = self.save / f"{self.name}.d2s"
                before = path.read_bytes()
                args = {**item, "changes": {"corrupt": o["id"]}}
                self.refused(mod, "item_edit_preview", args)
                self.refused(mod, "item_edit", args)
                self.assertEqual(path.read_bytes(), before)

    def test_the_same_outcome_applies_to_a_weapon_without_the_stat(self):
        spec = self.spec("The Grandfather")
        o = self.outcome(self.preview(spec)["corruptions"], "ignore-ac")
        self.assertTrue(o["forgeable"])
        self.assertNotIn("blocked", o)
        args = {**self.forge(spec), "changes": {"corrupt": o["id"]}}
        self.mgr.run("item_edit", args)
        self.char()

    def test_another_outcome_still_applies(self):
        spec = self.spec("Lightsabre")
        o = next(
            o
            for o in self.preview(spec)["corruptions"]
            if o["forgeable"] and "sock" not in o["mods"]
        )
        self.mgr.run("item_edit", {**self.forge(spec), "changes": {"corrupt": o["id"]}})
        self.char()

    def amulet(self) -> dict:
        """An enabled unique amulet that can get the `nofreeze` corruption and desecration."""
        for i, r in enumerate(TABLES.uniques):
            if (
                r.get("code", "").strip() != "amu"
                or r.get("enabled", "").strip() != "1"
            ):
                continue
            spec = {"quality": "unique", "id": i}
            try:
                pv = self.preview(spec)
            except Refused:
                continue
            if all(
                any(
                    o["forgeable"] and "nofreeze" in o["mods"]
                    for o in pv[k]
                    if "mods" in o
                )
                for k in ("corruptions", "desecrations")
            ):
                return spec
        self.skipTest("no unique amulet takes nofreeze twice")

    def test_a_desecration_the_forged_corruption_leaves_no_room_for(self):
        spec = self.amulet()
        cid = self.outcome(self.preview(spec)["corruptions"], "nofreeze")["id"]
        spec["corruption"] = cid
        outs = self.preview(spec)["desecrations"]
        d = self.outcome(outs, "nofreeze")
        self.assertEqual((d["forgeable"], d["blocked"]), (False, True))
        bad = dict(spec, desecration=d["id"])
        self.refused("nofreeze", "forge_preview", {"spec": bad})
        args = {"owner": self.name, "spec": bad, "where": "stash"}
        self.refused("nofreeze", "forge_item", args)
        other = next(o for o in outs if o["forgeable"])
        self.forge(dict(spec, desecration=other["id"]))
        self.char()

    def test_a_desecration_the_item_has_no_room_for(self):
        spec = self.amulet()
        cid = self.outcome(self.preview(spec)["corruptions"], "nofreeze")["id"]
        item = self.forge(dict(spec, corruption=cid))
        opts = self.mgr.run("item_edit_preview", {**item, "changes": {}})["options"]
        d = self.outcome(opts["desecrations"], "nofreeze")
        self.assertEqual((d["forgeable"], d["blocked"]), (False, True))
        path = self.save / f"{self.name}.d2s"
        before = path.read_bytes()
        args = {**item, "changes": {"desecrate": d["id"]}}
        self.refused("nofreeze", "item_edit", args)
        self.assertEqual(path.read_bytes(), before)
        other = next(o for o in opts["desecrations"] if o["forgeable"])
        self.mgr.run("item_edit", {**item, "changes": {"desecrate": other["id"]}})
        self.char()

    def test_corrupt_and_desecrate_in_one_edit(self):
        spec = self.amulet()
        pv = self.preview(spec)
        cid = self.outcome(pv["corruptions"], "nofreeze")["id"]
        did = self.outcome(pv["desecrations"], "nofreeze")["id"]
        item = self.forge(spec)
        both = {**item, "changes": {"corrupt": cid, "desecrate": did}}
        self.refused("nofreeze", "item_edit", both)
        opts = self.mgr.run("item_edit_preview", {**item, "changes": {"corrupt": cid}})
        d = self.outcome(opts["options"]["desecrations"], "nofreeze")
        self.assertTrue(d["blocked"])
        other = next(o for o in opts["options"]["desecrations"] if o["forgeable"])
        both["changes"]["desecrate"] = other["id"]
        self.mgr.run("item_edit", both)
        self.char()

    def test_an_amulet_with_the_stat_blocks_the_desecration(self):
        spec = self.spec("The Third Eye")
        pv = self.preview(spec)
        d = self.outcome(pv["desecrations"], "nofreeze")
        self.assertTrue(d["blocked"])
        cid = next(o["id"] for o in pv["corruptions"] if o["forgeable"])
        bad = dict(spec, corruption=cid, desecration=d["id"])
        self.refused("nofreeze", "forge_preview", {"spec": bad})

    def ease(self) -> tuple:
        """(Spellsteel's spec, its `ease` corruption, that one's roll, the table's lowest and highest roll)"""
        spec = self.spec("Spellsteel")
        o = self.outcome(self.preview(spec)["corruptions"], "ease")
        r = next(r for r in o["rolls"] if r["max"] < 0)
        p = next(
            p
            for p in forge._cube_props(
                TABLES, forge._cube(TABLES)[o["id"]], "x", "corruption"
            )
            if p.key == r["key"]
        )
        return spec, o, r, p.lo, p.hi

    def test_a_roll_is_offered_as_far_as_the_save_holds_it(self):
        spec, o, r, lo, hi = self.ease()
        sid = TABLES.stat("item_req_percent").id
        cols = column_set(ITEM_VERSION)
        own = forge.plan(TABLES, spec)["fields"]["stats"].get((sid, 0), 0)
        least = -_widths(TABLES, sid, cols)[1] - own
        self.assertGreater(least, lo)
        self.assertTrue(o["forgeable"])
        self.assertEqual((r["min"], r["max"], r["perfect_value"]), (least, hi, least))
        pv = self.preview(dict(spec, corruption=o["id"]))
        got = next(x for x in pv["rolls"] if x["key"] == r["key"])
        self.assertEqual((got["min"], got["value"]), (least, least))
        self.assertTrue(any("already has" in n for n in pv["notes"]))
        self.forge(dict(spec, corruption=o["id"]))
        self.char()

    def test_an_omitted_or_rerolled_roll_fits(self):
        spec, o, r, _, hi = self.ease()
        item = self.forge(spec)
        for changes in (
            {"corrupt": o["id"]},
            {"corrupt": o["id"], "reroll": [r["key"]]},
            {"corrupt": o["id"], "rolls": {r["key"]: hi}},
        ):
            with self.subTest(changes):
                pv = self.mgr.run("item_edit_preview", {**item, "changes": changes})
                v = pv["changes"]["rolls"][r["key"]]
                self.assertTrue(r["min"] <= v <= hi)
                if len(changes) == 1:
                    self.assertEqual(v, r["min"])
                    self.assertTrue(any("already has" in n for n in pv["notes"]))
        self.mgr.run("item_edit", {**item, "changes": {"corrupt": o["id"]}})
        self.char()

    def test_an_asked_roll_that_does_not_fit_is_refused(self):
        spec, o, r, lo, hi = self.ease()
        item = self.forge(spec)
        bad = {"corruption": o["id"], "rolls": {r["key"]: lo}}
        good = {"corruption": o["id"], "rolls": {r["key"]: hi}}
        self.refused("ease", "forge_preview", {"spec": {**spec, **bad}})
        self.forge({**spec, **good})
        path = self.save / f"{self.name}.d2s"
        before = path.read_bytes()
        changes = {"corrupt": o["id"], "rolls": bad["rolls"]}
        self.refused("ease", "item_edit", {**item, "changes": changes})
        self.assertEqual(path.read_bytes(), before)
        changes["rolls"] = good["rolls"]
        self.mgr.run("item_edit", {**item, "changes": changes})
        self.char()

    def test_limits_leave_the_kept_outcome_alone(self):
        cols = column_set(ITEM_VERSION)
        spec = self.amulet()
        o = self.outcome(self.preview(spec)["desecrations"], "res-all")
        self.assertIs(forge.fit_outcome(TABLES, o, {}, "amu", 99, cols), o)
        r = o["rolls"][0]
        # one of the four resistances has room for one less than the best roll: that one sets the limit
        sid = TABLES.stat("coldresist").id
        bits, add, _ = _widths(TABLES, sid, cols)
        held = {(sid, 0): (1 << bits) - add - r["max"]}
        cut = forge.fit_outcome(TABLES, o, held, "amu", 99, cols)
        self.assertEqual(o["rolls"][0], r)
        self.assertEqual(cut["rolls"][0]["max"], r["max"] - 1)
        self.assertEqual(cut["rolls"][0]["perfect_value"], r["max"] - 1)
        self.assertEqual(cut["rolls"][0]["min"], r["min"])
        self.assertNotEqual(cut["lines"], o["lines"])

    def test_two_rolls_are_limited_each_on_its_own(self):
        cols = column_set(ITEM_VERSION)
        for i, row in enumerate(forge._cube(TABLES)):
            if not forge._is_corruption_row(TABLES, row):
                continue
            probe = {"code": "7cr", "ilvl": 99}
            o = {"id": i, **forge._outcome_mods(TABLES, probe, row)}
            if len(o.get("rolls") or ()) == 2 and all(
                r["perfect_value"] == r["max"] for r in o["rolls"]
            ):
                break
        else:
            self.skipTest("no corruption with two rolls")
        a, b = o["rolls"]
        p = next(p for p in forge._outcome_props(TABLES, i) if p.key == a["key"])
        k, v = next(iter(forge._roll_adds(TABLES, p, p.hi, "7cr", 99, True).items()))
        bits, add, _ = _widths(TABLES, k[0], cols)
        held = {k: (1 << bits) - add - v}
        cut = forge.fit_outcome(TABLES, o, held, "7cr", 99, cols)["rolls"]
        self.assertLess(cut[0]["max"], a["max"])
        self.assertEqual(cut[1], b)

    def test_the_share_that_replaces_the_item_leaves_the_blocked_out(self):
        outs = self.preview(self.spec("Lightsabre"))["corruptions"]
        self.assertTrue(any(o.get("blocked") for o in outs))
        gone = sum(o["chance"] for o in outs if o["output"] != "useitem")
        self.assertEqual(left_out(outs)[0], round(gone, 2))
