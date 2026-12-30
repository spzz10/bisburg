"""The number asked for on a new item in chat is the number the item will show: a per-level stat at the
character's level (Fortitude's life, stored 8-12, is +90 to +135 at level 90) and an ethereal armour's defense
after x5/4."""

from __future__ import annotations

import unittest

from localedit import engine
from localedit.resolve import Resolver, _stat_name

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, Sandbox, base
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

HIGH, LOW = "Ninety", "Firstlevel"


class StatName(unittest.TestCase):
    def test_no_stray_dot_from_a_decimal(self):
        for line in (
            "+1.5 to Life per character level",
            "+1 to Life per character level",
        ):
            self.assertEqual(_stat_name(line), "Life per character level")


@unittest.skipIf(NO_DATA, NO_DATA)
class ShownRollNumbersNewItem(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.new(HIGH, 90)

    def new(self, name: str, level: int):
        self.mgr.run(
            "new_character", {"name": name, "char_class": "Paladin", "level": level}
        )

    def ask_for(self, item: str, on: str, stats: str, who=HIGH, do="give", **more):
        eth = "ethereal " if more.get("ethereal") else ""
        place = f" in my {more['where']}" if more.get("where") else ""
        request = f"{do} me an {eth}{item} in a {on} with {stats}{place}"
        cmd = {"do": do, "item": item, "base": on, **more}
        rv = Resolver(self.mgr)
        return engine._read(rv, request, who, True, rv.characters(), [cmd], {}).result

    def fortitude(self, stats: str, who=HIGH, **more):
        return self.ask_for("fortitude", "archon plate", stats, who, **more)

    def step(self, res):
        """The one step of a plan without a question."""
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual(len(res.steps), 1)
        return res.steps[0]

    def rolls(self, res) -> dict:
        return self.step(res).args["spec"]["rolls"]

    def ask(self, res):
        """The one question of a plan that changes nothing."""
        self.assertEqual(res.steps, [])
        self.assertEqual(len(res.asks), 1)
        return res.asks[0]

    def click(self, ask, who=HIGH):
        self.assertEqual(len(ask.picks), 1, ask.question)
        return Resolver(self.mgr).resolve(ask.picks[0]["commands"], who)

    def test_life_per_level(self):
        for n, stored in ((90, 8), (112, 10), (135, 12)):
            res = self.fortitude(f"{n} life")
            self.assertEqual(self.rolls(res), {"r5": stored})
            self.assertIn(f"+{n}", self.step(res).line)
            self.assertIn("; other rolls perfect", self.step(res).line)
        step = self.step(res)
        self.assertIn("+135", str(self.mgr.run(step.op, step.args)["item"]))

    def test_equip(self):
        res = self.fortitude("135 life", do="equip")
        self.assertEqual([a.question for a in res.asks], [])
        step = res.steps[-1]  # after the strength it needs
        self.assertEqual(step.op, "equip_item")
        self.assertEqual(step.args["forge"]["rolls"], {"r5": 12})
        self.assertIn("+135", step.line)

    def test_a_number_the_roll_cannot_show(self):
        ask = self.ask(self.fortitude("120 life"))
        self.assertIn("cannot be exactly 120", ask.question)
        self.assertIn("123", ask.choices[0])
        self.assertEqual(self.rolls(self.click(ask)), {"r5": 11})

    def test_a_number_outside_the_shown_range(self):
        ask = self.ask(self.fortitude("150 life"))
        self.assertIn("90 to 135", ask.question)
        self.assertNotIn("8 to 12", ask.question)
        self.assertFalse(ask.question.startswith(". "), ask.question)
        self.assertIn("135", ask.choices[0])
        self.assertEqual(self.rolls(self.click(ask)), {"r5": 12})

    def test_enigma(self):
        for stats, want in (
            ("67 mf", {"r6": 6}),
            ("45 strength and 56 mf", {"r4": 4, "r6": 5}),
        ):
            res = self.ask_for("enigma", "mage plate", stats)
            self.assertEqual(self.rolls(res), want)

    def test_ethereal_defense(self):
        def made(stats):
            return self.ask_for("fortitude", base("uar"), stats, ethereal=True)

        res = made("900 defense")
        self.assertEqual(self.step(res).args["spec"]["base"], "uar")
        self.assertEqual(self.rolls(res), {"def": 720})
        self.assertIn("Defense 900", self.step(res).line)
        ask = self.ask(made("720 defense"))
        self.assertIn("791 to 912", ask.question)
        self.assertEqual(self.rolls(self.click(ask)), {"def": 633})

    def test_the_rolls_listed_have_shown_ranges(self):
        ask = self.ask(self.fortitude("10 dexterity"))
        self.assertIn("+90-135", ask.question)
        ask = self.ask(self.ask_for("enigma", "mage plate", "20 attributes"))
        self.assertIn("+45-67", ask.question)
        self.assertIn("with 67 ", ask.question)

    def test_level_one_still_takes_the_stored_number(self):
        self.new(LOW, 1)
        self.assertEqual(self.rolls(self.fortitude("10 life", LOW)), {"r5": 10})
        ask = self.ask(self.fortitude("135 life", LOW))
        self.assertIn("can be 1, not 135", ask.question)
        self.assertEqual(self.rolls(self.click(ask, LOW)), {"r5": 12})

    def test_an_ordinary_roll_is_unchanged(self):
        self.assertEqual(self.rolls(self.fortitude("28 all res")), {"r6": 28})
        ask = self.ask(self.fortitude("40 all res"))
        self.assertIn("can be 25 to 30, not 40", ask.question)

    def test_the_shared_stash_takes_the_stored_number(self):
        res = self.fortitude("12 life", where="shared stash")
        self.assertEqual(self.step(res).args["owner"], "shared")
        self.assertEqual(self.rolls(res), {"r5": 12})
        ask = self.ask(self.fortitude("135 life", where="shared stash"))
        self.assertIn("can be 8 to 12, not 135", ask.question)
        self.assertFalse(ask.question.startswith("."), ask.question)


if __name__ == "__main__":
    unittest.main()
