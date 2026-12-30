"""A chat edit asked for together with a change the chat cannot make ("upgrade my vipermagi and make it perfect") is
asked back: the question names the item and that part, and its one choice makes the other change. The part is never
dropped without saying so."""

from __future__ import annotations

import unittest

from localedit import engine, rehearse
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO = "Ninety"
NAMES = "needs a whole table set (string.tbl)"
VIPER = "Skin of the Vipermagi"
LOW = {"u2": 20, "u4": 5}


def edit(item: str = "vipermagi", **more) -> dict:
    return {"do": "edit", "item": item, **more}


PERFECT = edit(rolls="perfect")


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class EditUndoneParts(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )

    def make(self, item: str = "vipermagi", rolls: dict | None = LOW) -> None:
        entry = Resolver(self.mgr).cat.find(item).entry
        spec = {"quality": "unique", "id": entry.id, "rolls": rolls or {}}
        self.mgr.run("forge_item", {"owner": WHO, "spec": spec, "where": "inventory"})

    def read(self, request: str, *cmds: dict):
        rv = Resolver(self.mgr)
        return engine._read(
            rv, request, WHO, True, rv.characters(), [dict(c) for c in cmds], {}
        ).result

    def changes(self, plan) -> list:
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertTrue(plan.steps)
        return [(s.op, s.args) for s in plan.steps]

    def ask(self, request: str, *cmds: dict):
        plan = self.read(request, *cmds)
        self.assertEqual([s.line for s in plan.steps], [])
        self.assertEqual(len(plan.asks), 1, [a.question for a in plan.asks])
        self.assertNotIn("already is like that", plan.asks[0].question)
        return plan.asks[0]

    def click(self, ask):
        self.assertEqual(len(ask.picks), 1, ask.question)
        self.assertIn(" @", ask.picks[0]["commands"][0]["item"])
        return rehearse.rehearse(Resolver(self.mgr), ask.picks[0]["commands"], WHO)

    def asked(self, request: str, *cmds: dict, words=("upgrade",), plain=None):
        """Asked back about `words`; the click gives the plan of the request without them."""
        ask = self.ask(request, *cmds)
        self.assertIn(VIPER, ask.question)
        self.assertIn("from the chat", ask.question)
        for w in words:
            self.assertIn(w, ask.question)
        want = self.read("make my vipermagi perfect", plain or PERFECT)
        self.assertEqual(self.changes(self.click(ask)), self.changes(want))
        return ask

    def planned(self, request: str, *cmds: dict) -> None:
        self.changes(self.read(request, *(cmds or (PERFECT,))))

    # ------------------------------------------------------------ asked back
    def test_upgrade_and_perfect(self):
        self.make()
        ask = self.asked("upgrade my vipermagi and make it perfect", PERFECT)
        self.assertIn("Edit item on the Character tab can", ask.question)

    def test_perfect_and_upgraded(self):
        self.make()
        self.asked("make my vipermagi perfect and upgraded", PERFECT)

    def test_perfect_and_desecrate(self):
        self.make()
        ask = self.asked(
            "make my vipermagi perfect and desecrate it", PERFECT, words=("desecrate",)
        )
        self.assertNotIn("Character tab", ask.question)  # not offered for an armour

    def test_perfect_and_personalize(self):
        self.make()
        ask = self.asked(
            "make my vipermagi perfect and personalize it",
            PERFECT,
            words=("personalize",),
        )
        self.assertIn("Edit item on the Character tab can", ask.question)

    def test_other_wordings(self):
        self.make()
        for request in (
            "Upgrade and perfect my vipermagi",
            "can you make my vipermagi perfect, and also upgrade it please?",
            "make my upgraded vipermagi perfect and upgrade it again",
            "upgrade my arach and vipermagi, and make them perfect",
            "perfect my arach and my vipermagi, then upgrade them",
            "upgrade my vipermagi to elite and make it perfect",
            "upgrade my vipermagi to a wyrmhide and make it perfect",
            "make my vipermagi upgraded, perfect",
            "i want my vipermagi perfect and upped",
            "upgrade my skin of the vipermagi and make it perfect",
        ):
            with self.subTest(request):
                self.asked(request, PERFECT)

    def test_two_parts_are_one_question(self):
        self.make()
        self.asked(
            "upgrade my vipermagi, make it perfect and personalize it",
            PERFECT,
            words=("upgrade", "personalize"),
        )

    def test_two_edits_are_one_question(self):
        self.make()
        both = edit(rolls="perfect", ethereal=True)
        ask = self.ask(
            "upgrade my vipermagi, make it perfect and make it ethereal",
            PERFECT,
            edit(ethereal=True),
        )
        want = self.read("make my vipermagi perfect and ethereal", both)
        self.assertEqual(self.changes(self.click(ask)), self.changes(want))

    def test_minmax_reading(self):
        self.make()
        self.asked("upgrade my vipermagi and make it perfect", {"do": "minmax"})

    def test_a_reason_instead_of_the_editor(self):
        self.make("maras", {"u3": 4})
        ask = self.ask(
            "make my maras perfect and desecrate it", edit("maras", rolls="perfect")
        )
        self.assertIn("only a corrupted amulet is desecrated", ask.question)
        self.assertNotIn("Character tab", ask.question)
        self.changes(self.click(ask))
        ask = self.ask(
            "upgrade my maras and make it perfect", edit("maras", rolls="perfect")
        )
        self.assertIn("it is on its highest base", ask.question)
        self.assertNotIn("Character tab", ask.question)

    # ------------------------------------------------------------ nothing left to do
    def test_already_perfect(self):
        self.make(rolls=None)
        for request in (
            "upgrade my vipermagi and make it perfect",
            "make my vipermagi perfect and upgraded",
        ):
            with self.subTest(request):
                ask = self.ask(request, PERFECT)
                self.assertIn("upgrade", ask.question)
                self.assertNotIn("Make only", ask.question)
                self.assertEqual((ask.picks, ask.choices), ([], []))

    def test_upgrade_alone(self):
        self.make()
        ask = self.ask("upgrade my vipermagi", edit())
        self.assertIn("I cannot upgrade", ask.question)
        self.assertEqual(ask.picks, [])

    def test_the_other_part_is_refused_too(self):
        self.make()
        ask = self.ask("upgrade my vipermagi and give it 6 sockets", edit(sockets=6))
        self.assertIn("I cannot upgrade", ask.question)
        again = self.click(ask)  # its own question, with its own choice
        self.assertEqual(again.steps, [])
        self.assertIn("socket", again.asks[0].question)

    # ------------------------------------------------------------ planned as before
    def test_a_word_that_describes_the_item(self):
        self.make()
        for request in (
            "make my upgraded vipermagi perfect",
            "make my upgraded vipermagi perfect and put it in my stash",
            "i have my vipermagi upgraded, make it perfect",
            "make my vipermagi perfect, do not upgrade it",
            "make my vipermagi perfect but not upgraded",
            "make my vipermagi perfect like my upgraded shako",
        ):
            with self.subTest(request):
                self.planned(request)

    def test_another_item(self):
        self.make()
        for request in (
            "upgrade my arach and make my vipermagi perfect",
            "make my vipermagi perfect and upgrade my arach",
            "make my vipermagi perfect and my arach upgraded",
            "make my vipermagi perfect, take my arach and upgrade it",
            "upgrade my helm to a shako and make my vipermagi perfect",
            "make my vipermagi perfect and give me an upgraded shako",
        ):
            with self.subTest(request):
                self.planned(request, PERFECT)

    def test_upgrade_that_means_the_rolls(self):
        self.make()
        for request in (
            "upgrade my vipermagi to perfect rolls",
            "upgrade my vipermagi's rolls to perfect",
        ):
            with self.subTest(request):
                self.planned(request)

    def test_gear_and_equip(self):
        self.make()
        plan = self.read("upgrade my gear", {"do": "minmax"})
        for a in plan.asks:
            self.assertNotIn("cannot upgrade", a.question)
        self.mgr.run("set_stats", {"name": WHO, "strength": 160})
        plan = self.read("upgrade my helm to a shako", {"do": "equip", "item": "shako"})
        self.assertIn("equip_item", [op for op, _ in self.changes(plan)])

    def test_supported_edits(self):
        self.make()
        for request, more in (
            (
                "set all res on my vipermagi to 25",
                {"set": [{"stat": "all res", "value": 25}]},
            ),
            ("make my vipermagi roll low and ethereal", {"ethereal": True}),
            ("give my vipermagi 1 socket", {"sockets": 1}),
            (
                "put a perfect topaz in my vipermagi with 1 socket",
                {"sockets": 1, "fill": ["perfect topaz"]},
            ),
        ):
            with self.subTest(request):
                self.planned(request, edit(**more))


if __name__ == "__main__":
    unittest.main()
