""" "Delete all my ..." deletes every identical copy: a delete must not make the key of a later one invalid."""

from __future__ import annotations

import unittest
from collections import Counter
from unittest import mock

from localedit import engine
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import Sandbox, base
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

SORC = "Phasinghydravid"  # has no Super Healing Potion
PALADIN = "PaladinHammerdi"  # has 47 Full Rejuvenation Potions


class LastCopyFirst(unittest.TestCase):
    def test_order(self):
        hits = [{"key": k} for k in ("aaa", "aaa-2", "aaa-10", "aaa-9", "bbb")]
        got = [h["key"] for h in Resolver._last_copy_first(hits)]
        self.assertEqual(got, ["aaa-10", "aaa-9", "aaa-2", "aaa", "bbb"])


@unittest.skipIf(NO_DATA, NO_DATA)
class DeleteIdenticalCopies(Sandbox):
    def plan(self, who: str, request: str, name: str) -> list:
        """The steps planned when the model answers with one remove; no error and no question."""
        command = {"do": "remove", "item": name}
        with mock.patch.object(engine.llm, "ask", return_value=([command], {})):
            u = engine.understand(Resolver(self.mgr), request, who)
        self.assertIsNone(u.error)
        self.assertEqual(u.result.asks, [])
        self.assertEqual({s.op for s in u.result.steps}, {"item_remove"})
        return u.result.steps

    def codes(self, who: str) -> Counter:
        """How many of each item code the character's file holds; the file must be clean."""
        return Counter(it.code.strip() for it in self.char(who).items.items)

    def test_two_identical(self):
        self.assertEqual(self.codes(SORC)["hp5"], 0)
        self.mgr.run(
            "item_add", {"owner": SORC, "code": "hp5", "where": "stash", "count": 2}
        )
        self.assertEqual(self.codes(SORC)["hp5"], 2)
        name = base("hp5").lower()
        steps = self.plan(SORC, f"delete all my {name}s", name)
        self.assertEqual(len(steps), 2)
        for s in steps:
            self.mgr.run(s.op, s.args)  # raises Refused when the key is gone
        self.assertEqual(self.codes(SORC)["hp5"], 0)

    def test_many_identical(self):
        before = self.codes(PALADIN)
        self.assertEqual(before["rvl"], 47)
        name = base("rvl").lower()
        steps = self.plan(PALADIN, f"delete all my {name}s", name)
        self.assertEqual(len(steps), 40)
        for s in steps:
            self.mgr.run(s.op, s.args)
        self.assertEqual(self.codes(PALADIN), before - Counter(rvl=40))

    def test_without_all(self):
        name = base("rvl").lower()
        self.assertEqual(len(self.plan(PALADIN, f"remove a {name}", name)), 1)


if __name__ == "__main__":
    unittest.main()
