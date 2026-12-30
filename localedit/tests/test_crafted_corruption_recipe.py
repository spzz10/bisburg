"""A crafted item whose corruption gives a stat that another recipe of its base also rolls (gloves with a target
defense corruption): it is read by the recipe that explains all its stats, not by one that takes a share of the
corruption's roll and leaves the item's own craft mods without a source."""

from __future__ import annotations

import random
import unittest

from pd2save import itemedit
from pd2save.d2s import Character

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import FIX, TABLES
except unittest.SkipTest as e:
    FIX, TABLES, NO_DATA = None, None, str(e)
else:
    NO_DATA = ""

TARGET_DEFENSE = 116
CRAFT = {"cast2": (5, 10, 10), "mana": (10, 20, 20), "mana-kill": (1, 3, 3)}


def _values(p) -> dict:
    return {r["key"]: r["value"] for r in p.rolls}


@unittest.skipIf(NO_DATA, NO_DATA)
class CraftedCorruptionRecipe(unittest.TestCase):
    def setUp(self):
        raw = (FIX / "saves_game_s14" / "PaladinHammerdi.d2s").read_bytes()
        self.gloves = next(
            i
            for i in Character.parse(raw, TABLES).items.items
            if i.code.strip() == "lgl" and i.quality == 8
        )
        self.plain = itemedit.plan(TABLES, self.gloves, {})
        rows = [
            o["id"]
            for o in self.plain.options["corruptions"]
            if o["forgeable"] and "reduce-ac" in o["mods"]
        ]
        self.assertTrue(rows, "no target defense corruption found")
        self.row = rows[0]
        p = itemedit.plan(TABLES, self.gloves, {"corrupt": self.row})
        self.built = itemedit.build(TABLES, self.gloves, p)

    def _target_defense(self, it) -> int:
        stats = itemedit.stat_dict(itemedit.decode(it, TABLES).main)
        return stats[(TARGET_DEFENSE, 0)]

    def _assert_own_recipe(self, p):
        craft = {
            r["property"]: (r["min"], r["max"])
            for r in p.rolls
            if r["key"].startswith("c")
        }
        self.assertEqual(craft, {k: v[:2] for k, v in CRAFT.items()})
        x3 = [r for r in p.rolls if r["property"] == "reduce-ac"]
        self.assertEqual([(r["key"], r["min"], r["max"]) for r in x3], [("x3", 15, 25)])
        for r in p.rolls:
            self.assertIsNotNone(r["value"], r["key"])
            self.assertTrue(r["min"] <= r["value"] <= r["max"], r)

    def test_uncorrupted_gloves_read_as_before(self):
        self.assertEqual(
            [(r["property"], r["min"], r["max"], r["value"]) for r in self.plain.rolls],
            [(k, *v) for k, v in CRAFT.items()] + [("defense", 2, 3, 3)],
        )

    def test_corrupted_gloves_keep_their_recipe(self):
        p = itemedit.plan(TABLES, self.built, {})
        self._assert_own_recipe(p)
        values = {r["property"]: r["value"] for r in p.rolls}
        self.assertEqual(
            {k: values[k] for k in CRAFT}, {k: v[2] for k, v in CRAFT.items()}
        )
        self.assertEqual(values["reduce-ac"], 25)

    def test_perfect_keeps_the_corruptions_maximum(self):
        p = itemedit.plan(TABLES, self.built, {"perfect": True})
        self.assertFalse(p.changes.get("rolls"), p.changes)
        self.assertEqual(
            self._target_defense(itemedit.build(TABLES, self.built, p)), 25
        )

    def test_reroll_stays_in_the_ranges(self):
        for seed in range(6):
            with self.subTest(seed=seed):
                p = itemedit.plan(
                    TABLES, self.built, {"reroll": True}, rnd=random.Random(seed)
                )
                self._assert_own_recipe(p)
                again = itemedit.build(TABLES, self.built, p)
                self.assertTrue(15 <= self._target_defense(again) <= 25)
                reopened = itemedit.plan(TABLES, again, {})
                self._assert_own_recipe(reopened)
                self.assertEqual(_values(reopened), _values(p))

    def test_corruption_roll_can_be_set(self):
        p = itemedit.plan(TABLES, self.built, {"rolls": {"x3": 15}})
        self.assertEqual(
            self._target_defense(itemedit.build(TABLES, self.built, p)), 15
        )

    def test_corrupt_and_reroll_in_one_edit(self):
        for seed in range(6):
            with self.subTest(seed=seed):
                p = itemedit.plan(
                    TABLES,
                    self.gloves,
                    {"corrupt": self.row, "reroll": True},
                    rnd=random.Random(seed),
                )
                self._assert_own_recipe(p)
                it = itemedit.build(TABLES, self.gloves, p)
                self.assertTrue(15 <= self._target_defense(it) <= 25)
                reopened = itemedit.plan(TABLES, it, {})
                self._assert_own_recipe(reopened)
                self.assertEqual(_values(reopened), _values(p))


if __name__ == "__main__":
    unittest.main()
