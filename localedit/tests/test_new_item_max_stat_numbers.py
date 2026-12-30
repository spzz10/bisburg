"""The number asked for on a new item in chat is kept when its stat is called "max": "a frostburn with 35 max mana"
is Increase Maximum Mana 35%, while "max rolls", "max mf" and "4 max sockets" still choose no roll."""

from __future__ import annotations

import unittest

from localedit import engine
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO = "Ninety"
FULL = "the trimmed tables have no text for this stat"


class StatPiece(unittest.TestCase):
    def piece(self, text: str):
        return Resolver._stat_piece(text.split())

    def test_max_beside_a_stat_is_a_roll(self):
        for text, stat, n in (
            ("35 max mana", "max mana", 35),
            ("max mana 35", "max mana", 35),
            ("35 maximum mana", "maximum mana", 35),
            ("max 20 all res", "max all res", 20),
            ("max rolls 20 all res", "max rolls all res", 20),
        ):
            self.assertEqual(self.piece(text), [{"stat": stat, "value": n}], text)

    def test_no_roll(self):
        for text in (
            "max rolls",
            "max mf",
            "max",
            "35 max",
            "35 max rolls",
            "4 sockets",
            "4 max sockets",
            "max 4 os",
            "4 max eth",
        ):
            self.assertEqual(self.piece(text), [], text)


class PickRoll(unittest.TestCase):
    MANA = ("mana", ["Increase Maximum Mana 35%"])
    FIRE = ("fire", ["Fire Resist +30%"])
    MAX_FIRE = ("maxfire", ["+4% to Maximum Fire Resist"])

    def test_the_stat_as_said_comes_first(self):
        both = [self.FIRE, self.MAX_FIRE]
        self.assertEqual(Resolver._pick_roll("max fire res", both), ["maxfire"])
        self.assertEqual(Resolver._pick_roll("max fire res", [self.FIRE]), ["fire"])

    def test_without_increased_before_without_max(self):
        cands = [self.MANA, ("plain", ["+35 to Mana"])]
        said = "increased maximum mana"
        self.assertEqual(Resolver._pick_roll(said, cands), ["mana"])
        self.assertEqual(Resolver._pick_roll(said, cands[1:]), ["plain"])

    def test_nothing_left_matches_nothing(self):
        for said in ("max", "increased", "increased max"):
            self.assertEqual(Resolver._pick_roll(said, [self.FIRE]), [], said)


@unittest.skipIf(NO_DATA, NO_DATA)
class NewItemMaxStatNumbers(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )

    def ask_for(self, item: str, stats: str, do="give", said=None, **more):
        request = f"{do} me {said or 'a ' + item} with {stats}"
        cmd = {"do": do, "item": item, **more}
        rv = Resolver(self.mgr)
        return engine._read(rv, request, WHO, True, rv.characters(), [cmd], {}).result

    def steps(self, res):
        """The steps of a plan without a question."""
        self.assertEqual([a.question for a in res.asks], [])
        return res.steps

    def spec(self, res) -> dict:
        steps = self.steps(res)
        self.assertEqual(len(steps), 1)
        return steps[0].args["spec"]

    def ask(self, res):
        """The one question of a plan that changes nothing."""
        self.assertEqual(res.steps, [])
        self.assertEqual(len(res.asks), 1)
        return res.asks[0]

    def chosen(self, spec: dict) -> dict:
        """{property: stored value} of the rolls the plan sets."""
        rolls = self.mgr.run("forge_preview", {"spec": spec})["rolls"]
        prop = {r["key"]: r.get("property") or r["key"] for r in rolls}
        return {prop[k]: v for k, v in (spec.get("rolls") or {}).items()}

    def test_max_stamina(self):
        res = self.ask_for(
            "dwarf star", "35 max stamina", said="2 dwarf stars", count=2
        )
        steps = self.steps(res)
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertEqual(list(step.args["spec"]["rolls"].values()), [35])
            self.assertIn("35 Maximum Stamina; other rolls perfect", step.line)

    def test_equip(self):
        step = self.steps(self.ask_for("dwarf star", "35 max stamina", do="equip"))[-1]
        self.assertEqual(step.op, "equip_item")
        self.assertEqual(list(step.args["forge"]["rolls"].values()), [35])

    def test_max_as_emphasis(self):
        for item, stats, want in (
            ("torch", "max 20 all res", {"res-all": 20}),
            ("shako", "max 141 defense", {"defense": 141}),
            ("annihilus", "max rolls 20 all res", {"res-all": 20}),
            ("annihilus", "20 all res and max rolls", {"res-all": 20}),
            ("annihilus", "max rolls and 20 all res", {"res-all": 20}),
        ):
            with self.subTest(item=item, stats=stats):
                self.assertEqual(
                    self.chosen(self.spec(self.ask_for(item, stats))), want
                )

    def test_out_of_range_click(self):
        ask = self.ask(self.ask_for("shako", "max 200 defense"))
        self.assertIn("can be 98 to 141, not 200", ask.question)
        self.assertEqual(len(ask.picks), 1)
        res = Resolver(self.mgr).resolve(ask.picks[0]["commands"], WHO)
        self.assertEqual(self.chosen(self.spec(res)), {"defense": 141})

    def test_no_roll_chosen(self):
        for item, stats in (
            ("shako", "max rolls"),
            ("shako", "max mf"),
            ("tomb reaver", "max sockets"),
            ("tomb reaver", "4 max sockets"),
        ):
            with self.subTest(item=item, stats=stats):
                self.assertNotIn("rolls", self.spec(self.ask_for(item, stats)))

    def test_a_stat_the_item_does_not_roll(self):
        ask = self.ask(self.ask_for("shako", "15 max fire res"))
        self.assertIn('has no roll like "15 max fire res"', ask.question)

    @unittest.skipUnless(BASE_STRINGS, FULL)
    def test_max_mana(self):
        for stats in (
            "35 max mana",
            "max mana 35",
            "35 maximum mana",
            "35% increased maximum mana",
        ):
            with self.subTest(stats=stats):
                res = self.ask_for("frostburn", stats)
                self.assertEqual(list(self.spec(res)["rolls"].values()), [35])
                self.assertIn(
                    "Increase Maximum Mana 35%; other rolls perfect", res.steps[0].line
                )

    @unittest.skipUnless(BASE_STRINGS, FULL)
    def test_max_mana_out_of_range(self):
        ask = self.ask(self.ask_for("frostburn", "60 max mana"))
        self.assertIn("can be 20 to 40, not 60", ask.question)
        self.assertEqual(len(ask.picks), 1)
        res = Resolver(self.mgr).resolve(ask.picks[0]["commands"], WHO)
        self.assertEqual(list(self.spec(res)["rolls"].values()), [40])

    @unittest.skipUnless(BASE_STRINGS, FULL)
    def test_max_resistances(self):
        res = self.ask_for("guardian angel", "4 max fire res")
        self.assertEqual(list(self.spec(res)["rolls"].values()), [4])
        self.assertIn("+4% to Maximum Fire Resist", res.steps[0].line)
        ask = self.ask(self.ask_for("guardian angel", "4 max res"))
        self.assertIn('Which roll of Guardian Angel is "max res"', ask.question)


if __name__ == "__main__":
    unittest.main()
