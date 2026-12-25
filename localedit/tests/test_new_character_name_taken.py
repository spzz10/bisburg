"""A request that makes a new character whose name the folder already has, or a name the save tool refuses, is
answered with the question about the name: nothing of it is planned for the existing character of that name or
for the selected one. A command for another character the request names still stands.
"""

from __future__ import annotations

import unittest

from localedit import engine, ground, rehearse
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

CHARS = [
    {"name": "eeeee", "class": "Paladin", "level": 1},
    {"name": "PaladinHammerdi", "class": "Paladin", "level": 75},
    {"name": "Phasinghydravid", "class": "Sorceress", "level": 96},
]
HAMMY = (
    "make a new level 90 paladin called PaladinHammerdi and put an enigma on him",
    [
        {
            "do": "new_character",
            "name": "PaladinHammerdi",
            "class": "Paladin",
            "level": 90,
        },
        {"do": "equip", "item": "enigma"},
    ],
)
GOLD_HIM = (
    "make a new paladin called eeeee and give him 1m gold",
    [
        {"do": "new_character", "name": "eeeee", "class": "Paladin"},
        {"do": "gold", "gold": 1000000},
    ],
)
GOLD_CLASS = (
    "make a new paladin called eeeee and give the paladin 1m gold",
    [
        {"do": "new_character", "name": "eeeee", "class": "Paladin"},
        {"do": "gold", "gold": 1000000, "character": "paladin"},
    ],
)
SORC_SKILLS = (
    "make a new level 90 sorc called Phasinghydravid with 20 blizzard",
    [
        {
            "do": "new_character",
            "name": "Phasinghydravid",
            "class": "Sorceress",
            "level": 90,
        },
        {
            "do": "skills",
            "skills": [{"skill": "Blizzard", "points": 20}],
            "character": "Phasinghydravid",
        },
    ],
)
BAD1 = {"do": "new_character", "name": "Bad1", "class": "Paladin", "level": 90}


@unittest.skipIf(NO_DATA, NO_DATA)
class NewCharacterNameTaken(Sandbox):
    def test_ground_keeps_only_the_name_question(self):
        for request, cmds in (HAMMY, GOLD_CLASS):
            out, notes = ground.ground(request, cmds, CHARS)
            self.assertEqual([c["do"] for c in out], ["ask"], request)
            self.assertIn("There already is a", out[0]["question"])
            self.assertIn(ground.NAME_TAKEN, notes)

    def test_read_plans_nothing_and_asks_the_name(self):
        rv = Resolver(self.mgr)
        for request, cmds in (HAMMY, GOLD_HIM, SORC_SKILLS):
            u = engine._read(rv, request, "Phasinghydravid", True, CHARS, cmds, {})
            self.assertEqual(u.result.steps, [], request)
            asks = [a.question for a in u.result.asks]
            self.assertEqual(len(asks), 1, asks)
            self.assertIn("There already is a", asks[0])
        u = engine._read(rv, HAMMY[0], "Phasinghydravid", True, CHARS, HAMMY[1], {})
        self.assertEqual(
            [a.question for a in u.result.asks],
            [
                "What should the new Paladin be called? There already is a PaladinHammerdi."
            ],
        )

    def test_a_command_for_another_character_stays(self):
        out, _ = ground.ground(
            "make a new paladin called eeeee and give Phasinghydravid 1m gold",
            [
                {"do": "new_character", "name": "eeeee", "class": "Paladin"},
                {"do": "gold", "gold": 1000000, "character": "Phasinghydravid"},
            ],
            CHARS,
        )
        self.assertEqual([c["do"] for c in out], ["ask", "gold"])
        self.assertEqual(out[1]["character"], "Phasinghydravid")

    def test_rehearse_tries_nothing_for_a_refused_name(self):
        rv = Resolver(self.mgr)
        for second in (
            {"do": "gold", "gold": 1000},
            {"do": "gold", "gold": 1000, "character": "Bad1"},
        ):
            plan = rehearse.rehearse(rv, [BAD1, second], "Phasinghydravid")
            self.assertEqual(plan.steps, [], second)
            asks = [a.question for a in plan.asks]
            self.assertEqual(len(asks), 1, asks)
            self.assertIn("Name must be", asks[0])
            self.assertFalse(
                any("There is no character called" in q for q in asks), asks
            )
        plan = rehearse.rehearse(
            rv,
            [BAD1, {"do": "gold", "gold": 1000, "character": "Phasinghydravid"}],
            "Phasinghydravid",
        )
        self.assertEqual([s.op for s in plan.steps], ["set_gold"])


if __name__ == "__main__":
    unittest.main()
