"""A quality word on a new item in chat that no command can carry ("an upgraded vipermagi", "a superior archon
plate", "an unid shako") is asked back, with one choice that makes the item without it. A plain one is never made
without saying so."""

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


def give(item: str, **more) -> dict:
    return {"do": "give", "item": item, **more}


def equip(item: str, **more) -> dict:
    return {"do": "equip", "item": item, **more}


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class NewItemQualities(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.mgr.run("set_stats", {"name": WHO, "strength": 160})

    def read(self, request: str, *cmds: dict):
        rv = Resolver(self.mgr)
        return engine._read(
            rv, request, WHO, True, rv.characters(), [dict(c) for c in cmds], {}
        ).result

    def made(self, plan) -> list:
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertTrue(plan.steps)
        return [(s.op, s.args) for s in plan.steps]

    def asks(self, request: str, *cmds: dict, name: str, word: str):
        """The one question of a request that plans nothing; it names the item and the word."""
        plan = self.read(request, *cmds)
        self.assertEqual([s.line for s in plan.steps], [])
        self.assertEqual(len(plan.asks), 1, [a.question for a in plan.asks])
        ask = plan.asks[0]
        self.assertIn(name, ask.question)
        self.assertIn(word, ask.question)
        self.assertRegex(ask.question, "^I cannot make (a|the) ")
        self.assertIn("from the chat", ask.question)
        self.assertEqual(len(ask.picks), 1)
        return ask

    def click(self, ask):
        return rehearse.rehearse(Resolver(self.mgr), ask.picks[0]["commands"], WHO)

    def check(self, request: str, cmd: dict, name: str, word: str, plain: str) -> None:
        """Asked back, and the click gives the plan of `plain`, the request without the word."""
        ask = self.asks(request, cmd, name=name, word=word)
        bare = {
            k: v.replace(f"{word} ", "").replace("unid ", "")
            if k in ("item", "base")
            else v
            for k, v in cmd.items()
        }
        self.assertEqual(self.made(self.click(ask)), self.made(self.read(plain, bare)))

    # ------------------------------------------------------------ asked back
    def test_give(self):
        for item in ("skin of the vipermagi", "upgraded skin of the vipermagi"):
            with self.subTest(item):
                self.check(
                    "give me an upgraded skin of the vipermagi",
                    give(item),
                    VIPER,
                    "upgraded",
                    "give me a skin of the vipermagi",
                )

    def test_give_a_plain_base(self):
        for item in ("archon plate", "superior archon plate"):
            with self.subTest(item):
                self.check(
                    "give me a superior archon plate",
                    give(item),
                    "Archon Plate",
                    "superior",
                    "give me an archon plate",
                )

    def test_equip(self):
        for item in ("shako", "unid shako"):
            with self.subTest(item):
                self.check(
                    "equip an unid shako",
                    equip(item),
                    "Harlequin Crest",
                    "unidentified",
                    "equip a shako",
                )

    def test_a_runeword_base(self):
        for request, base in (
            ("give me an enigma in a superior mage plate", "mage plate"),
            ("give me an enigma in a superior mage plate", "superior mage plate"),
            ("give me a superior mage plate enigma", "mage plate"),
        ):
            with self.subTest(request, base=base):
                self.check(
                    request,
                    give("enigma", base=base),
                    "Mage Plate",
                    "superior",
                    "give me an enigma in a mage plate",
                )

    def test_a_runeword_base_the_model_left_in_the_name_or_out(self):
        for item in ("enigma", "superior mage plate enigma"):
            with self.subTest(item):
                ask = self.asks(
                    "give me a superior mage plate enigma",
                    give(item),
                    name="Mage Plate",
                    word="superior",
                )
                [(_, args)] = self.made(self.click(ask))
                self.assertEqual(args["spec"]["quality"], "runeword")
                self.assertEqual(args["spec"]["base"], "xtp")

    def test_every_word(self):
        rv = Resolver(self.mgr)
        for said, word in (
            ("upgraded", "upgraded"),
            ("upped", "upgraded"),
            ("superior", "superior"),
            ("low quality", "low quality"),
            ("low-quality", "low quality"),
            ("inferior", "inferior"),
            ("crude", "crude"),
            ("cracked", "cracked"),
            ("unidentified", "unidentified"),
            ("unid", "unidentified"),
            ("desecrated", "desecrated"),
            ("personalized", "personalized"),
            ("personalised", "personalized"),
        ):
            for item in ("monarch", f"{said} monarch"):
                with self.subTest(said, item=item):
                    request = f"give me a {said} monarch"
                    cmds = rv.expand([give(item)], request)
                    res = rv.resolve(cmds, WHO, request)
                    self.assertEqual(res.steps, [])
                    self.assertEqual(len(res.asks), 1)
                    self.assertIn(f"Monarch {word} ", res.asks[0].question)
                    self.assertEqual(
                        res.asks[0].picks[0]["commands"], [give("monarch")]
                    )

    def test_words_between(self):
        rv = Resolver(self.mgr)
        for words in (
            "a superior 4 socket",
            "a superior 4os",
            "superior eth",
            "a superior ethereal 4 socketed",
            "a superior perfect",
            "an eth superior",
        ):
            with self.subTest(words):
                request = f"give me {words} monarch"
                res = rv.resolve([give("monarch")], WHO, request)
                self.assertEqual((len(res.steps), len(res.asks)), (0, 1))

    def test_two_words(self):
        ask = self.asks(
            "give me a superior unid monarch",
            give("monarch"),
            name="Monarch",
            word="superior and unidentified",
        )
        self.made(self.click(ask))

    def test_a_whole_set_is_one_question(self):
        ask = self.asks(
            "give me an unid tal rasha set",
            give("unid tal rasha set"),
            name="tal rasha set",
            word="unidentified",
        )
        self.assertEqual(len(self.made(self.click(ask))), 5)

    # ------------------------------------------------------------ the click keeps the rest
    def test_the_click_keeps_what_was_asked(self):
        ask = self.asks(
            "give me 2 superior eth 4 socket monarchs in my stash",
            give("monarch", count=2, sockets=4, ethereal=True, where="stash"),
            name="Monarch",
            word="superior",
        )
        [(op, args)] = self.made(self.click(ask))
        self.assertEqual(op, "item_add")
        self.assertEqual((args["count"], args["sockets"]), (2, 4))
        self.assertTrue(args["ethereal"])
        self.assertEqual(args["where"], "stash")

    def test_the_click_keeps_the_rolls(self):
        ask = self.asks(
            "give me an unid crown of ages with 25 all res",
            give("crown of ages"),
            name="Crown of Ages",
            word="unidentified",
        )
        plan = self.click(ask)
        self.made(plan)
        self.assertIn("All Resistances +25", plan.steps[0].line)

    def test_the_click_keeps_the_fillers(self):
        ask = self.asks(
            "give me a superior 4 socket monarch filled with perfect diamonds",
            give("monarch", sockets=4),
            name="Monarch",
            word="superior",
        )
        plan = self.click(ask)
        self.assertEqual(
            [op for op, _ in self.made(plan)],
            ["item_add", "item_edit"],
        )
        self.assertEqual(len(plan.steps[1].args["changes"]["fillers"]), 4)

    def test_the_click_keeps_the_mercenary_and_the_slot(self):
        rv = Resolver(self.mgr)
        for cmd in (
            equip("shako", merc=True),
            equip("monarch", slot="weapon swap", sockets=4),
        ):
            with self.subTest(cmd["item"]):
                res = rv.resolve([cmd], WHO, f"equip an unid {cmd['item']}")
                self.assertEqual(res.asks[0].picks[0]["commands"], [cmd])

    def test_the_click_keeps_the_variant(self):
        rv = Resolver(self.mgr)
        plain = rv.resolve(
            [give("rainbow facet")], WHO, "give me a cold die rainbow facet"
        ).steps
        self.assertEqual(len(plain), 1)
        ask = rv.resolve(
            [give("rainbow facet")], WHO, "give me a cold die unid rainbow facet"
        ).asks[0]
        got = rv.resolve(ask.picks[0]["commands"], WHO).steps
        self.assertEqual(got[0].args["spec"]["id"], plain[0].args["spec"]["id"])

    # ------------------------------------------------------------ must not change
    def test_upgrade_as_a_verb(self):
        for request in (
            "upgrade my helm to a shako",
            "i want my helm upgraded to a shako",
        ):
            with self.subTest(request):
                [(op, _)] = self.made(self.read(request, equip("shako")))
                self.assertEqual(op, "equip_item")

    def test_upgrade_my_gear(self):
        cmd = {"do": "minmax"}
        a, b = (self.read(r, cmd) for r in ("upgrade my gear", "min max my gear"))
        self.assertEqual(
            ([s.line for s in a.steps], [x.question for x in a.asks]),
            ([s.line for s in b.steps], [x.question for x in b.asks]),
        )

    def test_names_that_hold_such_a_word(self):
        for name in ("scroll of identify", "tome of identify"):
            with self.subTest(name):
                self.made(self.read(f"give me a {name}", give(name)))

    def test_a_table_name_that_starts_with_the_word(self):
        rv = Resolver(self.mgr)
        monarch = rv.cat.by_name["monarch"]
        rv.cat.by_name = {**rv.cat.by_name, "superior monarch": monarch}
        res = rv.resolve([give("superior monarch")], WHO, "give me a superior monarch")
        self.assertEqual((len(res.steps), len(res.asks)), (1, 0))

    def test_a_word_of_another_item(self):
        """The Shako is made; only the edit of an item the character does not have is asked back."""
        plan = self.read(
            "give me a shako and make my upgraded vipermagi perfect",
            give("shako"),
            {"do": "edit", "item": "vipermagi", "rolls": "perfect"},
        )
        self.assertEqual([s.op for s in plan.steps], ["forge_item"])
        self.assertNotIn("from the chat", " ".join(a.question for a in plan.asks))

    def test_one_of_two_new_items(self):
        for request, first, second in (
            ("give me a shako and a superior monarch", "shako", "monarch"),
            ("give me a vipermagi upgraded, a shako", "shako", None),
            (
                "give me an unid tal rasha belt and a tal amulet",
                "tal rasha belt",
                "tal amulet",
            ),
            (
                "give me an archon plate and a superior plate mail",
                "archon plate",
                "plate mail",
            ),
        ):
            with self.subTest(request):
                plan = self.read(request, *[give(x) for x in (first, second) if x])
                self.assertEqual(len(plan.steps), 1)
                self.assertEqual(len(plan.asks), 1 if second else 0)

    def test_the_same_item_with_and_without_the_word(self):
        rv = Resolver(self.mgr)
        request = "give me a superior monarch and a monarch"
        rv._cmds = cmds = [give("monarch"), give("monarch")]
        res = [rv.resolve([c], WHO, request) for c in cmds]
        self.assertEqual([len(r.asks) for r in res], [1, 0])

    def test_words_that_already_work(self):
        for request, cmd in (
            ("give me a perfect ethereal shako", give("shako", ethereal=True)),
            ("give me a slammed shako", give("shako", corrupt="random")),
            ("give me a corrupted shako", give("shako", corrupt="random")),
            ("give me a white monarch", give("monarch")),
            ("give me a normal monarch", give("monarch")),
        ):
            with self.subTest(request):
                plan = self.read(request, cmd)
                self.assertNotIn(
                    "from the chat", " ".join(a.question for a in plan.asks)
                )

    def test_an_item_the_character_has(self):
        self.mgr.run(
            "forge_item",
            {"owner": WHO, "spec": {"quality": "unique", "id": 248}, "where": "stash"},
        )
        plan = self.read("equip my upgraded shako", equip("shako"))
        [(op, args)] = self.made(plan)
        self.assertEqual(op, "equip_item")
        self.assertIn("key", args)


if __name__ == "__main__":
    unittest.main()
