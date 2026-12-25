"""Asking for the level a character already has keeps its experience, and the chat says nothing would change."""

from __future__ import annotations

import unittest

from localedit import rehearse
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, TABLES, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

SORC = "Phasinghydravid"  # level 96


@unittest.skipIf(NO_DATA, NO_DATA)
class SameLevel(Sandbox):
    def put_exp(self, exp: int) -> None:
        path, ch = self.mgr.load_char(SORC)
        ch.set_stat("experience", exp)
        path.write_bytes(ch.to_bytes())

    def set_level(self, level: int) -> int:
        """The experience the saved file holds after the level is set."""
        self.mgr.run("set_level", {"name": SORC, "level": level})
        ch = self.char(SORC)
        self.assertEqual((ch.level, ch.get_stat("level")), (level, level))
        return ch.get_stat("experience")

    def test_experience_inside_the_level_is_kept(self):
        lo, hi = TABLES.exp_for_level(96), TABLES.exp_for_level(97)
        for exp in (lo, (lo + hi) // 2, hi - 1):
            self.put_exp(exp)
            self.assertEqual(self.set_level(96), exp)

    def test_experience_outside_the_level_is_reset(self):
        lo, hi = TABLES.exp_for_level(96), TABLES.exp_for_level(97)
        for exp in (lo - 1, hi):
            self.put_exp(exp)
            self.assertEqual(self.set_level(96), lo)

    def test_highest_level(self):
        top = TABLES.max_level()
        lo = TABLES.exp_for_level(top)
        self.assertEqual(self.set_level(top), lo)
        self.put_exp(lo + 1000)
        self.assertEqual(self.set_level(top), lo + 1000)
        self.put_exp(lo - 1)
        self.assertEqual(self.set_level(top), lo)

    def test_another_level_starts_at_its_beginning(self):
        for level in (97, 95):
            self.put_exp(TABLES.exp_for_level(96) + 1000)
            self.assertEqual(self.set_level(level), TABLES.exp_for_level(level))
            self.set_level(96)

    def test_chat_says_it_is_that_level_already(self):
        cmds = [{"do": "level", "level": 96}, {"do": "gold", "gold": 1234}]
        rv = Resolver(self.mgr)
        for res in (rv.resolve(cmds, SORC), rehearse.rehearse(rv, cmds, SORC)):
            self.assertEqual([s.op for s in res.steps], ["set_gold"])
            self.assertEqual(
                [a.question for a in res.asks], [f"{SORC} is level 96 already."]
            )

    def test_a_new_character_at_that_level_is_no_question(self):
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        new = {"do": "new_character", "name": "Hammy", "class": "Paladin", "level": 90}
        for level in (
            {"do": "level", "level": 90},
            {"do": "level", "level": 90, "character": "hammy"},
        ):
            plan = rehearse.rehearse(Resolver(self.mgr), [new, level], SORC)
            self.assertEqual([s.op for s in plan.steps], ["new_character"])
            self.assertEqual(plan.asks, [])


if __name__ == "__main__":
    unittest.main()
