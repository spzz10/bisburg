"""An item already on weapon set II before a request is replaced rather than treated as placed by the request.

Pre-existing set II items must neither block the free-hand shield pairing for a weapon-or-shield runeword
("a cta and a spirit on my swap") nor trigger a clash question naming an item the player never mentioned.
Two items from the same request that cannot share weapon set II still produce the clash question.
"""

from __future__ import annotations

import unittest

from localedit import rehearse
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""


@unittest.skipIf(NO_DATA, NO_DATA)
class SwapClashExistingItems(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.run("set_level", {"name": self.name, "level": 90})
        self.mgr.run("set_stats", {"name": self.name, "strength": 60, "dexterity": 140})

    def _equip_buckler_on_swap(self) -> None:
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [{"do": "equip", "item": "buckler", "slot": "weapon swap"}],
            self.name,
            "put a buckler on my swap",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertTrue(plan.steps)
        for s in plan.steps:
            self.mgr.run(s.op, s.args)
        self.assertIn(12, rehearse._worn(self.mgr, self.name))  # swap left

    def _base_of(self, step) -> str:
        spec = step.args.get("forge") or step.args.get("spec") or {}
        return spec["base"]

    def _cta_and_spirit_plan(self):
        return rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "cta", "slot": "weapon swap"},
                {"do": "equip", "item": "spirit", "slot": "weapon swap"},
            ],
            self.name,
            "a cta and a spirit on my swap",
        )

    def test_existing_buckler_does_not_block_cta_and_spirit_shield_pairing(self):
        self._equip_buckler_on_swap()
        plan = self._cta_and_spirit_plan()
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 2)
        self.assertTrue(all(s.args.get("weapon_set") == 2 for s in eq))
        cta, spirit = (self._base_of(s) for s in eq)
        self.assertTrue(TABLES.is_type(cta, "weap"))
        self.assertFalse(TABLES.item(cta).twohanded)
        self.assertTrue(TABLES.is_type(spirit, "shld"))

    def test_existing_buckler_is_replaced_by_spirit_shield_without_clash(self):
        self._equip_buckler_on_swap()
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [{"do": "equip", "item": "spirit shield", "slot": "weapon swap"}],
            self.name,
            "spirit shield on my swap",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 1)
        self.assertTrue(TABLES.is_type(self._base_of(eq[0]), "shld"))
        for s in plan.steps:
            self.assertNotIn("buckler", s.line.lower())

        # Also when paired with a weapon in the same request, replacing the existing Buckler must not clash
        paired = rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "cta", "slot": "weapon swap"},
                {"do": "equip", "item": "spirit shield", "slot": "weapon swap"},
            ],
            self.name,
            "a cta and a spirit shield on my swap",
        )
        self.assertEqual([a.question for a in paired.asks], [])
        paired_eq = [s for s in paired.steps if s.op == "equip_item"]
        self.assertEqual(len(paired_eq), 2)
        for s in paired.steps:
            self.assertNotIn("buckler", s.line.lower())

    def test_control_without_buckler_matches_same_plan(self):
        control = self._cta_and_spirit_plan()
        self.assertEqual([a.question for a in control.asks], [])
        control_eq = [s for s in control.steps if s.op == "equip_item"]
        self.assertEqual(len(control_eq), 2)
        control_bases = [(self._base_of(s), s.args.get("slot")) for s in control_eq]
        self.assertTrue(TABLES.is_type(control_bases[0][0], "weap"))
        self.assertFalse(TABLES.item(control_bases[0][0]).twohanded)
        self.assertTrue(TABLES.is_type(control_bases[1][0], "shld"))

        self._equip_buckler_on_swap()
        with_buckler = self._cta_and_spirit_plan()
        self.assertEqual([a.question for a in with_buckler.asks], [])
        with_eq = [s for s in with_buckler.steps if s.op == "equip_item"]
        self.assertEqual(
            [(self._base_of(s), s.args.get("slot")) for s in with_eq],
            control_bases,
        )

    def test_real_clash_within_same_request_still_asks(self):
        self._equip_buckler_on_swap()
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "insight", "slot": "weapon swap"},
                {"do": "equip", "item": "spirit shield", "slot": "weapon swap"},
            ],
            self.name,
            "an insight and a spirit shield on my swap",
        )
        self.assertEqual(len(plan.asks), 1)
        ask = plan.asks[0]
        self.assertIn("can't both go on weapon set II", ask.question)
        self.assertNotIn("buckler", ask.question.lower())
        self.assertEqual(len(ask.picks), 2)
        self.assertEqual(plan.steps, [])


if __name__ == "__main__":
    unittest.main()
