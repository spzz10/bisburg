"""An armour with its own enhanced defense, saved with a base defense inside the base's range, that a corruption
gives more enhanced defense: the corruption sets the base defense to maxac + 1, which is fixed. It is no roll of
an older season, and a reroll keeps it."""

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


def _def_rolls(p) -> list[dict]:
    return [r for r in p.rolls if r["key"] == "def"]


@unittest.skipIf(NO_DATA, NO_DATA)
class CorruptedArmorDefense(unittest.TestCase):
    def setUp(self):
        raw = (FIX / "saves_game_s14" / "PaladinHammerdi.d2s").read_bytes()
        self.boots = next(
            i
            for i in Character.parse(raw, TABLES).items.items
            if i.code.strip() == "lbt" and i.quality == 8
        )
        self.plain = itemedit.plan(TABLES, self.boots, {})

    def test_uncorrupted_boots_keep_their_defense_roll(self):
        rolls = _def_rolls(self.plain)
        self.assertEqual(len(rolls), 1)
        r = rolls[0]
        self.assertEqual((r["min"], r["max"], r["value"]), (2, 3, 3))
        self.assertTrue(r["editable"])

    def test_defense_after_an_enhanced_defense_corruption_is_fixed(self):
        rows = [
            o["id"]
            for o in self.plain.options["corruptions"]
            if o["forgeable"] and "ac%" in o["mods"]
        ]
        self.assertTrue(rows, "no enhanced-defense corruption found")
        for row in rows:
            for eth, saved in ((False, 4), (True, 5)):
                with self.subTest(row=row, ethereal=eth):
                    changes = {"corrupt": row, **({"ethereal": True} if eth else {})}
                    p = itemedit.plan(TABLES, self.boots, changes)
                    it = itemedit.build(TABLES, self.boots, p)
                    dec = itemedit.decode(it, TABLES)
                    self.assertEqual(dec.defense, saved)
                    self.assertEqual(itemedit._base_defense(dec), 4)

                    self.assertEqual(_def_rolls(itemedit.plan(TABLES, it, {})), [])

                    p = itemedit.plan(
                        TABLES, it, {"reroll": True}, rnd=random.Random(1)
                    )
                    again = itemedit.build(TABLES, it, p)
                    self.assertEqual(itemedit.decode(again, TABLES).defense, saved)

                    with self.assertRaises(itemedit.EditError):
                        itemedit.plan(TABLES, it, {"perfect": ["def"]})


if __name__ == "__main__":
    unittest.main()
