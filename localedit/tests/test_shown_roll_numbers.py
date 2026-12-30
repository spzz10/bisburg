"""The number in a chat edit is the number the item shows: a per-level stat at the character's level (Fortitude's
life, stored 8-12, is +90 to +135 at level 90) and an ethereal armour's defense after x5/4."""

from __future__ import annotations

import unittest

from localedit import engine
from localedit.resolve import Resolver, _stat_name

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, TABLES, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

HIGH, LOW = "Ninety", "Firstlevel"


class StatName(unittest.TestCase):
    def test_ethereal_defense_line(self):
        self.assertEqual(_stat_name("Defense 875 (ethereal x5/4)"), "Defense")
        self.assertEqual(_stat_name("Defense 700"), "Defense")


@unittest.skipIf(NO_DATA, NO_DATA)
class ShownRollNumbers(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())

    def make(self, name: str, base: str, rolls: dict, who=HIGH, level=90, **spec):
        rid = next(i for i, r in enumerate(TABLES.runes) if r.get("Rune Name") == name)
        self.mgr.run(
            "new_character", {"name": who, "char_class": "Paladin", "level": level}
        )
        spec = {"quality": "runeword", "id": rid, "base": base, "rolls": rolls, **spec}
        self.mgr.run("forge_item", {"owner": who, "spec": spec, "where": "inventory"})

    def edit(self, item: str, stats: dict, who=HIGH, **more):
        said = " and ".join(f"{s} to {n}" for s, n in stats.items())
        eth = "ethereal with " if more.get("ethereal") else ""
        cmd = {
            "do": "edit",
            "item": item,
            "set": [{"stat": s, "value": n} for s, n in stats.items()],
            **more,
        }
        return self.read(f"make my {item} {eth}{said}", [cmd], who)

    def read(self, request: str, cmds: list, who=HIGH):
        rv = Resolver(self.mgr)
        return engine._read(rv, request, who, True, rv.characters(), cmds, {}).result

    def step(self, res):
        """The one step of a plan without a question."""
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual([s.op for s in res.steps], ["item_edit"])
        return res.steps[0]

    def rolls(self, res) -> dict:
        return self.step(res).args["changes"]["rolls"]

    def ask(self, res):
        """The one question of a plan that changes nothing, with its one button."""
        self.assertEqual(res.steps, [])
        self.assertEqual(len(res.asks), 1)
        self.assertEqual(len(res.asks[0].picks), 1, res.asks[0].question)
        return res.asks[0]

    def click(self, ask, who=HIGH):
        return Resolver(self.mgr).resolve(ask.picks[0]["commands"], who)

    def test_life_per_level(self):
        self.make("Fortitude", "uar", {"r5": 8})
        for n, stored in ((101, 9), (112, 10), (123, 11), (135, 12)):
            step = self.step(self.edit("fortitude", {"life": n}))
            self.assertEqual(step.args["changes"], {"rolls": {"r5": stored}})
            self.assertTrue(step.line.endswith(f"-> {n}"), step.line)

    def test_a_number_the_roll_cannot_show(self):
        self.make("Fortitude", "uar", {"r5": 8})
        ask = self.ask(self.edit("fortitude", {"life": 120}))
        self.assertIn("120", ask.question)
        self.assertIn("123", ask.question)
        self.assertIn("123", ask.choices[0])
        self.assertEqual(self.rolls(self.click(ask)), {"r5": 11})

    def test_a_number_outside_the_shown_range(self):
        self.make("Fortitude", "uar", {"r5": 8})
        ask = self.ask(self.edit("fortitude", {"life": 150}))
        self.assertIn("can be 90 to 135, not 150", ask.question)
        self.assertNotIn("8 to 12", ask.question)
        self.assertIn("135", ask.choices[0])
        self.assertEqual(self.rolls(self.click(ask)), {"r5": 12})
        ask = self.ask(self.edit("fortitude", {"life": 12}))
        self.assertIn("can be 90 to 135, not 12", ask.question)

    def test_one_question_for_several_stats(self):
        self.make("Fortitude", "uar", {"r5": 8, "def": 700}, ethereal=True)
        ask = self.ask(self.edit("fortitude", {"life": 120, "defense": 950}))
        self.assertIn("123", ask.question)
        self.assertIn("791 to 912", ask.question)
        self.assertEqual(self.rolls(self.click(ask)), {"r5": 11, "def": 730})

    def test_the_rolls_listed_have_shown_ranges(self):
        self.make("Fortitude", "uar", {"r5": 8})
        res = self.edit("fortitude", {"strength": 10})
        self.assertIn("(90 to 135)", res.asks[0].question)
        self.assertNotIn("(8 to 12)", res.asks[0].question)

    def test_magic_find_per_level(self):
        self.make("Enigma", "xtp", {"r4": 4, "r6": 4})
        self.assertEqual(self.rolls(self.edit("enigma", {"mf": 67})), {"r6": 6})
        self.assertEqual(self.rolls(self.edit("enigma", {"strength": 56})), {"r4": 5})

    def test_ethereal_defense(self):
        self.make("Fortitude", "uar", {"def": 700}, ethereal=True)
        step = self.step(self.edit("fortitude", {"defense": 900}))
        self.assertEqual(step.args["changes"], {"rolls": {"def": 720}})
        self.assertTrue(step.line.endswith("-> 900"), step.line)
        ask = self.ask(self.edit("fortitude", {"defense": 720}))
        self.assertIn("Defense on Fortitude", ask.question)
        self.assertIn("791 to 912", ask.question)
        ask = self.ask(self.edit("fortitude", {"defense": 904}))
        self.assertIn(self.rolls(self.click(ask))["def"], (722, 723, 724))

    def test_defense_not_ethereal_and_made_ethereal(self):
        self.make("Fortitude", "uar", {"def": 700})
        self.assertEqual(
            self.rolls(self.edit("fortitude", {"defense": 720})), {"def": 720}
        )
        step = self.step(self.edit("fortitude", {"defense": 900}, ethereal=True))
        self.assertEqual(
            step.args["changes"], {"rolls": {"def": 720}, "ethereal": True}
        )

    def test_level_one_still_takes_the_stored_number(self):
        self.make("Fortitude", "uar", {"r5": 8}, LOW, 1)
        self.assertEqual(
            self.rolls(self.edit("fortitude", {"life": 12}, LOW)), {"r5": 12}
        )

    def test_a_shared_stash_item_gives_the_rate(self):
        self.make("Fortitude", "uar", {"r5": 8})
        rv = Resolver(self.mgr)
        self.assertIsNone(rv._level_shown(HIGH, {"merc": False, "owner": "shared"}))
        roll = {"key": "r5", "property": "hp/lvl", "min": 8, "max": 12, "value": 8}
        rate = dict(roll, line="+1 to Life per character level")
        self.assertIsNone(rv._shown_values(rate, False, False, 90))

    def test_an_ordinary_roll_is_unchanged(self):
        self.make("Fortitude", "uar", {"r5": 8, "r6": 25})
        step = self.step(self.edit("fortitude", {"all res": 28}))
        self.assertEqual(list(step.args["changes"]["rolls"].values()), [28])
        self.assertTrue(step.line.endswith("-> 28"), step.line)
        ask = self.ask(self.edit("fortitude", {"all res": 40}))
        self.assertIn("can be 25 to 30, not 40", ask.question)


if __name__ == "__main__":
    unittest.main()
