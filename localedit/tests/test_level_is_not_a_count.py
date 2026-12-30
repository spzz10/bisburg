"""The number of a level or tier label ("a level 30 stone of jordan", "ilvl 6 monarch") is never how many to make."""

from __future__ import annotations

import unittest

from localedit import engine, ground
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

SOJ = "stone of jordan"


@unittest.skipIf(NO_DATA, NO_DATA)
class LevelIsNotACount(Sandbox):
    def read(self, request: str, *cmds: dict) -> list[dict]:
        rv = Resolver(self.mgr)
        u = engine._read(
            rv, request, "PaladinHammerdi", True, rv.characters(), list(cmds), {}
        )
        return u.grounded

    def count(self, request: str, item: str, **fields) -> int:
        """How many the one grounded give makes when the model answers `item` with `fields`."""
        out, _ = ground.ground(request, [{"do": "give", "item": item, **fields}], [])
        gives = [c for c in out if c["do"] == "give"]  # "max level" adds its own
        self.assertEqual(len(gives), 1, request)
        return gives[0].get("count", 1)

    def test_a_level_is_no_count(self):
        for request, item, n in (
            ("give me a level 30 stone of jordan", SOJ, 30),
            ("give me a level-30 stone of jordan", SOJ, 30),
            ("give me a LVL: 30 stone of jordan", SOJ, 30),
            ("give me an ilvl 6 monarch", "monarch", 6),
            ("give me an ilvl=6 monarch", "monarch", 6),
            ("give me an item level 8 archon plate", "archon plate", 8),
            ("give me a character level 40 shako", "shako", 40),
            ("give me a clvl 40 shako", "shako", 40),
            ("give me a level five monarch", "monarch", 5),
            ("give me a level twenty five monarch", "monarch", 5),
            ("give me a tier 3 monarch", "monarch", 3),
        ):
            with self.subTest(request):
                self.assertIsNone(ground.count_before(item, request))
                self.assertEqual(self.count(request, item), 1)
                self.assertEqual(self.count(request, item, count=n), 1)

    def test_a_count_beside_a_level_stays(self):
        for request, item, n in (
            ("give me 3 level 5 monarchs", "monarchs", 3),
            ("give me three item level 5 monarchs", "monarchs", 3),
            ("give me 2x ilvl 5 eth monarchs", "monarchs", 2),
            ("5 level 5 monarchs", "monarchs", 5),
            ("5x level 5 monarchs", "monarchs", 5),
            ("level 5 monarch x5", "monarch", 5),
            ("make me max level, 2 stone of jordan", SOJ, 2),
            ("make me max level 2 stone of jordan", SOJ, 2),
            ("max character level 2 stone of jordan", SOJ, 2),
            ("i am level 30, 2 stone of jordan please", SOJ, 2),
            ("level 30 and 3 stone of jordan", SOJ, 3),
            ("2 tier 3 maps and 4 tier 1 maps", "tier 1 map", 4),
        ):
            with self.subTest(request):
                self.assertEqual(ground.count_before(item, request), n)
                self.assertEqual(self.count(request, item), n)
                self.assertEqual(self.count(request, item, count=n), n)

    def test_plain_counts_are_unchanged(self):
        for request, item, n in (
            ("dusk shroud x2", "dusk shroud", 2),
            ("2x ber", "ber", 2),
            ("50 ber runes", "ber rune", 50),
            ("two 4os monarchs", "monarch", 2),
            ("3 5/5 fire facets", "fire facets", 3),
        ):
            with self.subTest(request):
                self.assertEqual(ground.count_before(item, request), n)
                self.assertEqual(self.count(request, item), n)

    def test_the_whole_reading(self):
        for request, n in (
            ("give me a level 30 stone of jordan", 1),
            ("level 30 stone of jordan", 1),
            ("give me 3 level 5 stone of jordan", 3),
        ):
            for fields in ({}, {"count": n}, {"count": 30}):
                if fields.get("count") == 30 and "30" not in request:
                    continue
                with self.subTest(request, fields=fields):
                    out = self.read(request, {"do": "give", "item": SOJ, **fields})
                    self.assertEqual([c["do"] for c in out], ["give"])
                    self.assertEqual(out[0].get("count", 1), n)

    def test_the_character_level_is_still_set(self):
        for request, n in (
            ("level 30 and 3 stone of jordan", 3),
            ("set me to level 30 stone of jordan too", 1),
        ):
            for fields in ({}, {"count": 30}):
                with self.subTest(request, fields=fields):
                    out = self.read(
                        request,
                        {"do": "level", "level": 30},
                        {"do": "give", "item": SOJ, **fields},
                    )
                    self.assertEqual([c["do"] for c in out], ["level", "give"])
                    self.assertEqual(out[0]["level"], 30)
                    self.assertEqual(out[1].get("count", 1), n)


if __name__ == "__main__":
    unittest.main()
