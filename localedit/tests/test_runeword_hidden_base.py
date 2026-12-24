"""A runeword's base is never auto-picked from a base the game never drops. The game reads the `spawnable` cell of
Armor/Weapons/Misc.txt as a number, so a blank cell is 0: the hidden two-handed Phase Blade (7cr2) and Wirt's Leg
(leg) have it blank and are not candidates (runewords.candidate_bases). A base the player names is unchanged:
"black" in "wirt's leg" is still made in it. The test tables have the `spawnable` column; a table set without
it keeps every base (the old behaviour), checked here with the column taken out. Codes, not shown names, are
asserted: the trimmed tables show keys for names."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit.resolve import Ask, Resolver
from pd2save import forge
from pd2save.gamedata import items as I
from pd2save.gamedata import runewords as RW

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests import support
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    support, TABLES, Sandbox, NO_DATA = None, None, unittest.TestCase, str(e)
else:
    NO_DATA = ""


@unittest.skipIf(NO_DATA, NO_DATA)
class CandidateBases(unittest.TestCase):
    def test_hidden_bases_are_not_candidates(self):
        cands = RW.candidate_bases(TABLES)
        self.assertNotIn("7cr2", cands)
        self.assertNotIn("leg", cands)
        self.assertIn("7cr", cands)
        self.assertTrue(
            any(TABLES.item(c).kind == "misc" for c in cands), "the quivers stay"
        )

    def test_tables_without_the_column_keep_every_base(self):
        raw = I._raw_base

        def no_column(t, code):
            return {k: v for k, v in raw(t, code).items() if k != "spawnable"}

        with mock.patch.object(I, "_raw_base", no_column):
            cands = RW.candidate_bases(TABLES)
        self.assertIn("7cr2", cands)
        self.assertIn("leg", cands)


@unittest.skipIf(NO_DATA, NO_DATA)
class RunewordBaseChoice(Sandbox):
    def test_auto_choice_never_takes_the_hidden_phase_blade(self):
        r = Resolver(self.mgr)
        for e in (e for e in r.cat.entries if e.kind == "runeword"):
            out = r._runeword_spec(e, None, "Paladin", None, None, 37)
            if isinstance(out, Ask):
                continue
            self.assertNotEqual(out[0]["base"], "7cr2", e.name)

    def test_a_named_base_is_unchanged(self):
        r = Resolver(self.mgr)
        rows = {
            x["id"]
            for x in forge.options(TABLES, "runeword", "", base="leg", limit=500)[
                "results"
            ]
        }
        e = next(e for e in r.cat.entries if e.kind == "runeword" and set(e.ids) & rows)
        out = r._runeword_spec(e, support.base("leg"), "Paladin", None, None, 37)
        self.assertNotIsInstance(out, Ask)
        self.assertEqual(out[0]["base"], "leg", e.name)


if __name__ == "__main__":
    unittest.main()
