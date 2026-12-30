"""The base defense roll of a low-quality armour (a new character's Buckler): the game gives it 3/4 of the base's
defense, rounded down, so its range is 3-4 and not the normal Buckler's 4-6."""

from __future__ import annotations

import random
import unittest
from dataclasses import replace
from unittest import mock

from pd2save import itemedit
from pd2save.d2s import Character
from pd2save.items import build_item, parse_item

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, TABLES, Sandbox
except unittest.SkipTest as e:
    EEEEE, TABLES, NO_DATA = None, None, str(e)
    Sandbox = unittest.TestCase
else:
    NO_DATA = ""


def _plan(it, changes=None, **kw):
    return itemedit.plan(TABLES, it, changes or {}, level=1, **kw)


def _edit(it, changes, **kw):
    return itemedit.build(TABLES, it, _plan(it, changes, **kw))


def _defense(it) -> int:
    return itemedit.decode(it, TABLES).defense


@unittest.skipIf(NO_DATA, NO_DATA)
class InferiorDefense(unittest.TestCase):
    def setUp(self):
        self.buckler = next(
            i
            for i in Character.parse(EEEEE.read_bytes(), TABLES).items.items
            if i.code.strip() == "buc"
        )
        self.assertEqual((self.buckler.quality, _defense(self.buckler)), (1, 3))

    def roll(self, it) -> dict:
        rolls = [r for r in _plan(it).rolls if r["key"] == "def"]
        self.assertEqual(len(rolls), 1)
        return rolls[0]

    def assert_range(self, it, value: int, lo: int, hi: int) -> None:
        r = self.roll(it)
        self.assertEqual(
            (r["value"], r["min"], r["max"], r["perfect_value"]), (value, lo, hi, hi)
        )
        self.assertNotIn("outside", r)
        self.assertNotIn("note", r)

    def saved_with(self, defense: int):
        dec = itemedit.decode(self.buckler, TABLES)
        dec.defense = defense
        return parse_item(itemedit.encode(dec, TABLES), 0, TABLES)[0]

    def test_the_games_own_defense_is_in_range(self):
        self.assert_range(self.buckler, 3, 3, 4)

    def test_perfect_is_the_reduced_top(self):
        p = _plan(self.buckler, {"perfect": True})
        self.assertEqual(p.changes, {"rolls": {"def": 4}})
        best = itemedit.build(TABLES, self.buckler, p)
        self.assertEqual(_defense(best), 4)
        self.assertEqual(_plan(best, {"perfect": True}).changes, {})

    def test_reroll_stays_in_the_reduced_range(self):
        got = {
            _defense(_edit(self.buckler, {"reroll": True}, rnd=random.Random(n)))
            for n in range(20)
        }
        self.assertLessEqual(got, {3, 4})

    def test_a_typed_defense_is_held_to_the_reduced_range(self):
        with self.assertRaisesRegex(itemedit.EditError, r"\b3\b.*\b4\b"):
            _plan(self.buckler, {"rolls": {"def": 5}})
        self.assertEqual(_defense(_edit(self.buckler, {"rolls": {"def": 4}})), 4)
        self.assertEqual(_plan(self.buckler, {"rolls": {"def": 3}}).changes, {})

    def test_sockets_and_a_corruption_keep_the_range(self):
        self.assertEqual(_defense(_edit(self.buckler, {"sockets": 1})), 3)
        rows = [
            o["id"]
            for o in _plan(self.buckler).options["corruptions"]
            if o["forgeable"]
        ]
        self.assertTrue(rows, "no forgeable corruption found")
        for row in rows:
            with self.subTest(row=row):
                it = _edit(self.buckler, {"corrupt": row, "perfect": True})
                self.assertEqual(_defense(it), 4)
                self.assert_range(it, 4, 3, 4)

    def test_a_defense_above_the_reduced_range_is_outside(self):
        it = self.saved_with(6)
        r = self.roll(it)
        self.assertTrue(r["outside"])
        self.assertIn("range 3-4", r["note"])
        self.assertEqual(_defense(_edit(it, {"perfect": True})), 6)
        self.assertEqual(_defense(_edit(it, {"rolls": {"def": 4}})), 4)

    def test_no_roll_when_the_reduced_ends_are_equal(self):
        base = replace(TABLES.item("buc"), minac=8, maxac=9)
        it = self.saved_with(6)
        with mock.patch.object(type(TABLES), "item", lambda _t, _code: base):
            rolls = itemedit.read_rolls(TABLES, itemedit.decode(it, TABLES)).rolls
        self.assertEqual([r for r in rolls if r.key == "def"], [])

    def test_a_normal_buckler_keeps_the_full_range(self):
        r = self.roll(build_item(TABLES, "buc"))
        self.assertEqual((r["min"], r["max"]), (4, 6))


@unittest.skipIf(NO_DATA, NO_DATA)
class InferiorDefenseTooltip(Sandbox):
    def test_the_character_tab_shows_the_reduced_range(self):
        items = self.mgr.op_items(self.name)["items"]
        roll = next(i for i in items if i["code"] == "buc")["defense_roll"]
        self.assertEqual(roll["range"], "3\u20134")
        self.assertNotEqual(roll.get("mark"), "outside")


if __name__ == "__main__":
    unittest.main()
