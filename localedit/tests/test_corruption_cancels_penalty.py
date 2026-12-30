"""A corruption roll that exactly cancels the item's own fixed penalty (Andariel's Visage: -20% fire resist and a
+20 all resistances corruption). The save then has no such stat at all, and the roll is still read and editable."""

from __future__ import annotations

import random
import unittest

from pd2save import forge, itemedit

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES
except unittest.SkipTest as e:
    TABLES, NO_DATA = None, str(e)
else:
    NO_DATA = ""

# unique, the corruption's mods, the property that cancels the penalty, its range, the penalty's stat
CASES = (
    ("Andariel's Visage", ["res-all"], "res-all", 15, 20, "fireresist"),
    ("Bloodletter", ["swing1"], "swing1", 30, 40, "item_fasterattackrate"),
    ("Darksight Helm", ["att", "light"], "light", 2, 4, "item_lightradius"),
)


def _main(it) -> dict:
    return itemedit.stat_dict(itemedit.decode(it, TABLES).main)


def _edit(it, changes: dict, rnd=None):
    """(plan, built item) of one edit."""
    p = itemedit.plan(TABLES, it, changes, rnd)
    return p, itemedit.build(TABLES, it, p)


@unittest.skipIf(NO_DATA, NO_DATA)
class CorruptionCancelsPenalty(unittest.TestCase):
    def case(self, name: str, mods: list, prop: str) -> tuple:
        uid = next(i for i, r in enumerate(TABLES.uniques) if r.get("index") == name)
        spec = {"quality": "unique", "id": uid}
        it, _ = forge.build(TABLES, spec, random.Random(1))
        rows = [
            o
            for o in itemedit.plan(TABLES, it, {}).options["corruptions"]
            if o.get("mods") == mods
        ]
        self.assertEqual(len(rows), 1, "the corruption was not found")
        key = rows[0]["rolls"][mods.index(prop)]["key"]
        return it, rows[0]["id"], key

    def roll(self, p, key: str, lo: int, hi: int) -> int:
        """The roll's value in a plan, after checking that it is editable and in its range."""
        r = next(r for r in p.rolls if r["key"] == key)
        self.assertEqual((r["min"], r["max"]), (lo, hi))
        self.assertTrue(r["editable"], r)
        self.assertNotIn("outside", r)
        self.assertTrue(lo <= r["value"] <= hi, r)
        return r["value"]

    def test_the_cancelling_roll_is_read(self):
        for name, mods, prop, lo, hi, stat in CASES:
            with self.subTest(name=name):
                it, row, key = self.case(name, mods, prop)
                stat = (TABLES.stat(stat).id, 0)
                self.assertLess(_main(it)[stat], 0)
                _, best = _edit(it, {"corrupt": row})
                self.assertNotIn(stat, _main(best))
                self.assertEqual(self.roll(_edit(best, {})[0], key, lo, hi), hi)

    def test_set_to_the_minimum_and_back_to_perfect(self):
        for name, mods, prop, lo, hi, stat in CASES:
            with self.subTest(name=name):
                it, row, key = self.case(name, mods, prop)
                stat = (TABLES.stat(stat).id, 0)
                _, best = _edit(it, {"corrupt": row})
                _, low = _edit(best, {"rolls": {key: lo}})
                _, want = _edit(it, {"corrupt": row, "rolls": {key: lo}})
                self.assertEqual(_main(low), _main(want))
                _, again = _edit(low, {"perfect": True})
                self.assertEqual(_main(again), _main(best))
                self.assertNotIn(stat, _main(again))

    def test_reroll_reads_back(self):
        for name, mods, prop, lo, hi, _ in CASES:
            with self.subTest(name=name):
                it, row, key = self.case(name, mods, prop)
                _, best = _edit(it, {"corrupt": row})
                for seed in range(8):
                    p, new = _edit(best, {"reroll": True}, random.Random(seed))
                    shown = self.roll(p, key, lo, hi)
                    self.assertEqual(
                        self.roll(_edit(new, {})[0], key, lo, hi), shown, seed
                    )

    def test_every_all_resistances_value_reads_back(self):
        name, mods, prop, lo, hi, _ = CASES[0]
        it, row, key = self.case(name, mods, prop)
        for v in range(lo, hi + 1):
            _, new = _edit(it, {"corrupt": row, "rolls": {key: v}})
            self.assertEqual(self.roll(_edit(new, {})[0], key, lo, hi), v)

    def test_corrupted_and_made_ethereal_in_one_edit(self):
        name, mods, prop, lo, hi, _ = CASES[0]
        it, row, key = self.case(name, mods, prop)
        eth = itemedit.plan(TABLES, it, {}).options["ethereal"]
        self.assertEqual((eth["current"], eth["can_set"]), (False, True))
        _, new = _edit(it, {"corrupt": row, "ethereal": True})
        p = _edit(new, {})[0]
        self.assertTrue(p.options["ethereal"]["current"])
        self.assertEqual(self.roll(p, key, lo, hi), hi)


if __name__ == "__main__":
    unittest.main()
