"""A class word before "torch" ("a sorc torch") is the class of the Hellfire Torch, not an item of its own."""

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


@unittest.skipIf(NO_DATA, NO_DATA)
class ClassTorchName(Sandbox):
    def lines(self, request: str, item: str) -> list[str]:
        """The plan's step lines when the model answers with one give of `item`; the plan asks nothing."""
        reply = ([{"do": "give", "item": item}], {})
        with mock.patch.object(engine.llm, "ask", return_value=reply):
            u = engine.understand(Resolver(self.mgr), request, "PaladinHammerdi")
        self.assertIsNone(u.error)
        self.assertEqual(u.result.asks, [])
        return [s.line for s in u.result.steps]

    def test_a_class_torch_is_one_item(self):
        for request, cls in (
            ("a sorc torch", "Sorceress"),
            ("a paladin torch", "Paladin"),
            ("a necro torch", "Necromancer"),
            ("paladin hellfire torch", "Paladin"),
        ):
            with self.subTest(request):
                lines = self.lines(request, "Hellfire Torch")
                self.assertEqual(len(lines), 1)
                self.assertIn(f"{cls} skills", lines[0])

    def test_a_class_torch_in_a_list(self):
        lines = self.lines("anni sorc torch", "Annihilus")
        self.assertEqual(len(lines), 2)
        self.assertIn("Annihilus", lines[0])
        self.assertIn("Sorceress skills", lines[1])

    def test_a_possessive_class_word_in_a_list(self):
        for request in ("anni sorc's torch", "anni sorc\u2019s torch"):
            with self.subTest(request):
                lines = self.lines(request, "Annihilus")
                self.assertEqual(len(lines), 2)
                self.assertIn("Annihilus", lines[0])
                self.assertIn("Sorceress skills", lines[1])

    def test_listed(self):
        rv = Resolver(self.mgr)
        self.assertEqual(rv.listed("shako arach soj"), ["shako", "arach", "soj"])
        self.assertEqual(rv.listed("sorc torch"), [])


if __name__ == "__main__":
    unittest.main()
