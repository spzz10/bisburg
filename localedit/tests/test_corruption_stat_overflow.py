"""A corruption whose stats do not fit in the item's save beside the item's own (Lightsabre already has Ignore
Target's Defense, a one-bit stat) is not offered, and asking for it is refused in plain words, with nothing
written. Outcomes that only pass the save field at one end of their roll stay as they are."""

from __future__ import annotations

import unittest

from localedit.resolve import left_out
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

    def test_a_roll_range_that_fits_at_one_end_stays_offered(self):
        spec = self.spec("Spellsteel")
        o = self.outcome(self.preview(spec)["corruptions"], "ease")
        self.assertTrue(o["forgeable"])
        r = next(r for r in o["rolls"] if r["min"] < 0)
        fits = {"corrupt": o["id"], "rolls": {r["key"]: r["max"]}}
        self.mgr.run("item_edit", {**self.forge(spec), "changes": fits})
        self.char()

    def test_the_share_that_replaces_the_item_leaves_the_blocked_out(self):
        outs = self.preview(self.spec("Lightsabre"))["corruptions"]
        self.assertTrue(any(o.get("blocked") for o in outs))
        gone = sum(o["chance"] for o in outs if o["output"] != "useitem")
        self.assertEqual(left_out(outs)[0], round(gone, 2))
