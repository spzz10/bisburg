"""A cube upgrade of an ethereal unique armour at its base's lowest defense gives the new base's minac, not one
below it: the saved defense is minac x 1.25 truncated, so its 4/5 can be a little under minac, and the place the
upgrade keeps is held at the range's low end. The top is not held (enhanced defense, D595.1)."""

from __future__ import annotations

import random
import unittest
from itertools import product

from pd2save import forge, itemedit
from pd2save.items import ethereal_defense

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES
except unittest.SkipTest as e:
    TABLES, NO_DATA = None, str(e)
else:
    NO_DATA = ""

# unique, upgraded base, that base's minac
CASES = (("Wormskull", "xh9", 60), ("Greyform", "xui", 106))


def _unique(name: str) -> int:
    return next(i for i, r in enumerate(TABLES.uniques) if r.get("index") == name)


def _edit(it, changes: dict, rnd=None):
    """(plan, built item) of one edit."""
    p = itemedit.plan(TABLES, it, changes, rnd)
    return p, itemedit.build(TABLES, it, p)


@unittest.skipIf(NO_DATA, NO_DATA)
class UpgradeEtherealLowDefense(unittest.TestCase):
    def bottom(self, name: str, eth: bool):
        """The unique with its defense roll at its base's minac."""
        spec = {"quality": "unique", "id": _unique(name), "ethereal": eth}
        it, _ = forge.build(TABLES, spec, random.Random(1))
        lo = TABLES.item(it.code.strip()).minac
        return _edit(it, {"rolls": {"def": lo}})[1]

    def check(self, it, changes: dict, minac: int, eth: bool):
        """The edit gives minac, its changes replay to the same item, and the roll reads back in range."""
        p, new = _edit(it, changes)
        self.assertEqual(p.changes["rolls"]["def"], minac)
        self.assertEqual(new.defense, ethereal_defense(minac) if eth else minac)
        self.assertEqual(_edit(it, p.changes)[1].defense, new.defense)
        rolls = itemedit.read_rolls(TABLES, itemedit.decode(new, TABLES)).rolls
        roll = next(r for r in rolls if r.key == "def")
        self.assertEqual((roll.value, roll.outside), (minac, False))

    def test_upgrade_gives_the_new_minimum(self):
        for (name, up, minac), eth in product(CASES, (False, True)):
            with self.subTest(name=name, ethereal=eth):
                self.check(self.bottom(name, eth), {"upgrade": up}, minac, eth)

    def test_upgrade_made_ethereal_gives_the_new_minimum(self):
        for name, up, minac in CASES:
            with self.subTest(name=name):
                it = self.bottom(name, False)
                self.check(it, {"upgrade": up, "ethereal": True}, minac, True)

    def test_perfect_and_reroll_stay_in_the_new_range(self):
        for (name, up, minac), eth in product(CASES, (False, True)):
            with self.subTest(name=name, ethereal=eth):
                it, top = self.bottom(name, eth), TABLES.item(up).maxac
                p, _ = _edit(it, {"upgrade": up, "perfect": True})
                self.assertEqual(p.changes["rolls"]["def"], top)
                p, _ = _edit(it, {"upgrade": up, "reroll": True}, random.Random(2))
                self.assertGreaterEqual(p.changes["rolls"]["def"], minac)
                self.assertLessEqual(p.changes["rolls"]["def"], top)

    def test_mapped_defense_holds_the_low_end_only(self):
        bhm, xh9, cap, xap = map(TABLES.item, ("bhm", "xh9", "cap", "xap"))
        self.assertEqual(
            forge.mapped_defense(bhm, xh9, ethereal_defense(33), ethereal=True), 60
        )
        above = ethereal_defense(cap.maxac + 2)
        self.assertGreater(
            forge.mapped_defense(cap, xap, above, ethereal=True), xap.maxac
        )


if __name__ == "__main__":
    unittest.main()
