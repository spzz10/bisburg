"""Two items of different kinds under one name (Crescent Moon is a unique amulet and a runeword): each button of
the "Which one?" question makes its own item instead of asking the same question again."""

from __future__ import annotations

import unittest

from localedit import catalog, rehearse
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

NAME = "Crescent Moon"


@unittest.skipIf(NO_DATA, NO_DATA)
class SameNameChoice(Sandbox):
    def setUp(self):
        super().setUp()
        self.cat = Resolver(self.mgr).cat
        self.rows = {
            e.kind: e
            for e in self.cat.by_name[catalog.fold(NAME)]
            if e.kind in ("unique", "runeword")
        }

    def plan(self, commands: list, request: str):
        return rehearse.rehearse(Resolver(self.mgr), commands, self.name, request)

    def click(self, item: str, kind: str) -> dict:
        """The forge spec the `kind` button of the question about `item` leads to."""
        request = f"give me a {item}"
        asked = self.plan([{"do": "give", "item": item}], request)
        self.assertEqual(len(asked.asks), 1)
        ask = asked.asks[0]
        self.assertNotIn("#", " ".join([ask.question, *ask.choices]))
        label = self.rows[kind].label()
        pick = next(p for p in ask.picks if p["label"] == label)
        plan = self.plan(pick["commands"], request)
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["forge_item"])
        self.assertNotIn("#", plan.steps[0].line)
        spec = plan.steps[0].args["spec"]
        self.assertEqual(spec["quality"], kind)
        return spec

    def test_each_button_makes_its_own_item(self):
        for item in (NAME, "crescent moon runeword"):
            with self.subTest(item=item):
                self.assertEqual(
                    self.click(item, "unique")["id"], self.rows["unique"].id
                )
                self.assertIn(
                    self.click(item, "runeword")["id"], self.rows["runeword"].ids
                )

    def test_the_runeword_button_keeps_the_base_the_player_named(self):
        self.assertEqual(
            self.click(f"{NAME} Winged Harpoon", "runeword")["base"], "7ts"
        )

    def test_a_numbered_name_respects_the_kinds_asked_for(self):
        rw = self.rows["runeword"]
        text = f"{NAME} #{rw.id}"
        self.assertFalse(self.cat.base(text).ok)
        self.assertEqual(self.cat.find(text).entry, rw)
        self.assertEqual(self.cat.find(text, ("runeword",)).entry, rw)

    def test_a_name_with_no_twin_of_another_kind_stays_bare(self):
        def alone(e) -> bool:
            same = self.cat.by_name[catalog.fold(e.name)]
            return e.kind != "item" and {o.kind for o in same} <= {e.kind, "item"}

        es = [e for e in self.cat.entries if alone(e)][:3]
        es += [e for e in self.cat.entries if e.name == "Rainbow Facet"][:2]
        es += [e for e in self.cat.entries if e.kind == "item"][:1]
        rv = Resolver(self.mgr)
        ask = rv._offer("Which one?", es, {"do": "give", "item": "x"})
        self.assertEqual(
            [p["commands"][0]["item"] for p in ask.picks], [e.name for e in es]
        )


if __name__ == "__main__":
    unittest.main()
