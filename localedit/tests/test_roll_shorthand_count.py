"""Numbers joined by slashes ("a 20/20 torch", "5/5 fire facet") are an item's rolls, never how many to make."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import engine, ground
from localedit.resolve import Resolver

# no test data: the plan check is skipped, the others need none
try:
    from localedit.tests.support import Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""


def count(request: str, item: str, **fields) -> int:
    """How many the grounded give makes when the model answers `item` with `fields`."""
    cmds, _ = ground.ground(request, [{"do": "give", "item": item, **fields}], [])
    assert len(cmds) == 1 and cmds[0]["do"] == "give", cmds
    return cmds[0].get("count", 1)


class RollShorthand(unittest.TestCase):
    def test_rolls_are_no_count(self):
        for request, item, n in (
            ("give me a 20/20 torch", "torch", 20),
            ("give me a 20 / 20 torch", "20 / 20 torch", 20),
            ("give me a 20/20/10 anni", "anni", 10),
            ("give me a 3/20/20 gheeds", "gheeds", 20),
            ("give me a 5/5 lightning facet die", "lightning facet die", 5),
        ):
            with self.subTest(request):
                self.assertIsNone(ground.count_before(item, request))
                self.assertEqual(count(request, item), 1)
                self.assertEqual(count(request, item, count=n), 1)

    def test_a_count_beside_rolls_stays(self):
        for request, n in (("3 5/5 fire facets", 3), ("two 5/5 fire facets", 2)):
            with self.subTest(request):
                self.assertEqual(count(request, "fire facets"), n)
                self.assertEqual(count(request, "fire facets", count=n), n)
                self.assertEqual(ground.plain_requests(request)[0][0]["count"], n)

    def test_plain_counts_are_unchanged(self):
        for request, item, n in (
            ("20 ber runes", "ber rune", 20),
            ("2x ber", "ber", 2),
            ("dusk shroud x2", "dusk shroud", 2),
            ("two 4os monarchs", "monarch", 2),
            ("3 perfect skulls", "skulls", 3),
        ):
            with self.subTest(request):
                self.assertEqual(count(request, item), n)
                self.assertEqual(count(request, item, count=n), n)

    def test_plain_request_and_copy(self):
        for request in ("20/20 torch", "a 20 / 20 torch"):
            self.assertEqual(
                ground.plain_requests(request), [[{"do": "give", "item": "torch"}]]
            )
        copy = [{"do": "copy", "item": "torch", "count": 20}]
        self.assertNotIn("count", ground.ground("copy my 20/20 torch", copy, [])[0][0])


@unittest.skipIf(NO_DATA, NO_DATA)
class RollShorthandPlan(Sandbox):
    def test_one_torch_is_planned(self):
        for fields in ({}, {"count": 20}):
            reply = ([{"do": "give", "item": "torch", **fields}], {})
            with (
                self.subTest(fields),
                mock.patch.object(engine.llm, "ask", return_value=reply),
            ):
                u = engine.understand(
                    Resolver(self.mgr), "give me a 20/20 torch", "PaladinHammerdi"
                )
                self.assertEqual(u.result.asks, [])
                self.assertEqual([s.op for s in u.result.steps], ["forge_item"])
                self.assertIn("Make Hellfire Torch", u.result.steps[0].line)


if __name__ == "__main__":
    unittest.main()
