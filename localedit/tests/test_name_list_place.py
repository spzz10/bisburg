"""A list of item names with a place ("shako arach soj in my stash") puts every item of the list in that place."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import engine
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

SORC = "Phasinghydravid"  # has a Horadric Cube


@unittest.skipIf(NO_DATA, NO_DATA)
class NameListPlace(Sandbox):
    def check(self, request: str, command: dict, where: str) -> None:
        """The model answers with one give; the plan has the three items, all for the one place."""
        with mock.patch.object(engine.llm, "ask", return_value=([command], {})):
            u = engine.understand(Resolver(self.mgr), request, SORC)
        self.assertIsNone(u.error)
        self.assertEqual(u.result.asks, [])
        self.assertEqual([s.args["where"] for s in u.result.steps], [where] * 3)

    def test_stash(self):
        give = {"do": "give", "item": "shako", "where": "stash"}
        self.check("shako arach soj in my stash", give, "stash")

    def test_cube(self):
        give = {"do": "give", "item": "jah", "where": "cube"}
        self.check("jah ith ber in my cube", give, "cube")

    def test_no_place(self):
        self.check("shako arach soj", {"do": "give", "item": "shako"}, "inventory")


if __name__ == "__main__":
    unittest.main()
