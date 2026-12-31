"""A chat request that removes a part or a property of an item ("remove the runes from my lore") never deletes the
item, nor a loose rune of that name. It asks, or for "not ethereal" plans the edit."""

from __future__ import annotations

import unittest

from localedit import engine, places
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO = "PaladinHammerdi"
NAMES = "needs a whole table set (string.tbl)"


def remove(*items: str) -> list[dict]:
    return [{"do": "remove", "item": i} for i in items]


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class RemovePartPlans(unittest.TestCase):
    """The plans only, on one sandbox: a loose Ber Rune in the inventory, an ethereal Shako in the stash."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.box = Sandbox()
        cls.box.setUp()
        cls.addClassCleanup(cls.box.tearDown)
        for f in cls.box.save.glob("*.d2s"):  # the other characters only cost time
            if f.stem != WHO:
                f.unlink()
        cls.rv = Resolver(cls.box.mgr)
        cls.chars = cls.rv.characters()
        cls.make("ber", "inventory")
        cls.make("shako", "stash", ethereal=True)

    @classmethod
    def make(cls, item: str, where: str, **more) -> None:
        cmd = {"do": "give", "item": item, "where": where, **more}
        for s in cls.rv.resolve([cmd], WHO, f"give me a {item}").steps:
            cls.box.mgr.run(s.op, s.args)

    def read(self, request: str, *items: str):
        cmds = remove(*items)
        return engine._read(self.rv, request, WHO, True, self.chars, cmds, {}).result

    def kept(self, request: str, *items: str) -> str:
        with self.subTest(request, items=items):
            plan = self.read(request, *items)
            self.assertEqual(plan.steps, [])
            self.assertEqual(len(plan.asks), 1)
            self.assertIn("Nothing is deleted", plan.asks[0].question)
            return plan.asks[0].question
        return ""

    def test_the_item_stays(self):
        for request in (
            "remove the runes from my lore",
            "delete all the runes in my lore",
            "clear the sockets of my lore",
            "strip the gems out of my lore",
            "get rid of the jewels in my lore",
            "pull both runes out of my lore",
            "destroy the ort in the lore",
            "take the sockets off my lore",
            "take the ort out of my lore",
            "unsocket my lore",
            "uncorrupt my lore",
            "remove the corruption from my lore",
            "remove the name from my lore",
            "remove the personalization from my lore",
            "remove all the runes that are in my lore",
            "delete the runes which are in my lore",
            "remove the runes i put in my lore",
            "unsocket everything from my lore",
            "my helm is a lore, remove the runes from my helm",
        ):
            said = self.kept(request, "lore")
            self.assertIn("from Lore (Cap),", said)
            self.assertIn("Character tab", said)

    def test_what_cannot_be_removed(self):
        said = self.kept("remove the corruption from my lore", "lore")
        self.assertIn("cannot take a corruption off", said)
        said = self.kept("remove the name from my lore", "lore")
        self.assertIn("Clear under Personalize", said)

    def test_the_part_as_the_command(self):
        self.kept("remove the ber from my lore", "ber")
        self.kept("remove the ber rune from my lore", "ber rune")
        self.kept("remove the runes from my lore", "runes")
        self.kept("take the jewel out of my lore", "jewel")
        self.kept("unsocket the ber", "ber")

    def test_not_ethereal(self):
        for request in (
            "make my shako not ethereal",
            "make my shako non-ethereal",
            "remove the ethereal from my shako",
            "take the ethereal off my shako",
        ):
            with self.subTest(request):
                plan = self.read(request, "shako")
                self.assertEqual([a.question for a in plan.asks], [])
                (step,) = plan.steps
                self.assertEqual(step.op, "item_edit")
                self.assertEqual(step.args["changes"], {"ethereal": False})
        for request, item in (
            ("make my lore not ethereal", "lore"),
            ("make my arachnid mesh not ethereal", "arachnid mesh"),
        ):
            with self.subTest(request):
                plan = self.read(request, item)
                self.assertEqual((plan.steps, len(plan.asks)), ([], 1))

    def test_an_item_on_a_character(self):
        self.kept("remove the runes from the lore on my paladin", "lore")
        self.kept("delete ber from the inventory, ort from my lore", "lore")

    def test_a_delete_beside_it(self):
        request = "remove the runes from my spirit shield and delete my boots"
        plan = self.read(request, "spirit shield", "boots")
        (ask,) = plan.asks
        self.assertIn("Nothing is deleted", ask.question)
        (step,) = plan.steps
        self.assertEqual(step.op, "item_remove")
        self.assertIn("Grim Tread", step.line)

    def test_still_deletes(self):
        for request, *items in (
            ("remove the key of terror from my stash", "key of terror"),
            ("delete the ber in my inventory", "ber"),
            ("delete the ber from my paladin", "ber"),
            ("delete the ber from my level 90 paladin", "ber"),
            ("delete the ber from my gold paladin", "ber"),
            ("delete the ber on me", "ber"),
            ("delete the ber from him", "ber"),
            ("delete the ber that is in my inventory", "ber"),
            ("delete ber from the inventory, lore from my head", "ber", "lore"),
            (
                "delete ber from the inventory, key of terror from my stash",
                "ber",
                "key of terror",
            ),
            ("delete the lore from my character", "lore"),
            ("remove my lore from my head", "lore"),
            ("delete the ethereal shako", "shako"),
            ("delete the corrupted barbarian's ear", "corrupted barbarian's ear"),
            ("remove the lore helm", "lore"),
            ("delete the ber and my lore", "ber", "lore"),
            ("delete my lore and my boots", "lore", "boots"),
        ):
            with self.subTest(request):
                plan = self.read(request, *items)
                self.assertEqual([a.question for a in plan.asks], [])
                self.assertEqual(
                    [s.op for s in plan.steps], ["item_remove"] * len(items)
                )


class ReadPartRemovals(unittest.TestCase):
    """The text alone."""

    def read(self, request: str) -> list[tuple[str, str]]:
        found = places.read_part_removals(
            request, {"ber", "jah", "ber rune"}.__contains__
        )
        return [(p.part, p.item) for p in found]

    def test_part_and_item(self):
        for request, *want in (
            ("remove the runes from my lore", ("runes", "lore")),
            ("get rid of all the gems in my shako", ("gems", "shako")),
            ("take the ber out of the lore helm", ("ber", "lore helm")),
            ("take ber off lore", ("ber", "lore")),
            ("remove all the runes that are in my lore", ("runes", "lore")),
            ("delete the runes which are in my lore", ("runes", "lore")),
            ("delete the ber that's in my lore", ("ber", "lore")),
            ("delete the ber i have in my lore", ("ber", "lore")),
            ("remove the runes i put in my lore", ("runes", "lore")),
            ("remove the runes currently socketed in my lore", ("runes", "lore")),
            ("remove the runes from the lore that is in my stash", ("runes", "lore")),
            ("remove the runes from it", ("runes", "it")),
            (
                "remove the runes from my lore and my boots",
                ("runes", "lore"),
                ("runes", "boots"),
            ),
            (
                "remove the runes from my lore and heart of the oak",
                ("runes", "lore"),
                ("runes", "heart of the oak"),
            ),
            ("delete the ber from my lore, boots from my stash", ("ber", "lore")),
            (
                "delete ber from my inventory, jah and ber from my lore",
                ("jah", "lore"),
                ("ber", "lore"),
            ),
            (
                "unsocket everything from my lore",
                ("runes, gems or jewels", "lore"),
            ),
            ("remove the ber and jah from my lore", ("ber", "lore"), ("jah", "lore")),
            ("remove the runes from the lore in my stash", ("runes", "lore")),
            ("remove the runes from my merc's insight", ("runes", "merc's insight")),
            ("strip the corruption off of my shako", ("corruption", "shako")),
            ("clear the personalized name on my soj", ("personalized name", "soj")),
            ("unsocket my lore please", ("runes, gems or jewels", "lore")),
            ("unsocket the ber from my lore", ("ber", "lore")),
            ("uncorrupt my shako", ("corruption", "shako")),
            ("make my shako non ethereal", ("ethereal", "shako")),
            (
                "delete my boots and remove the runes from my lore",
                ("runes", "lore"),
            ),
            (
                "remove the runes from my spirit shield and delete my boots",
                ("runes", "spirit shield"),
            ),
        ):
            with self.subTest(request):
                self.assertEqual(self.read(request), want)

    def test_none(self):
        for request in (
            "remove the key of terror from my stash",
            "delete the ber in my cube",
            "delete the runes that are in my stash",
            "delete the ber on me",
            "delete the ber from him",
            "delete the ber from her",
            "delete the ber i have on myself",
            "delete ber from the inventory, lore from my stash",
            "delete the ber from my stash and the lore",
            "remove the jewel from my inventory",
            "delete the ber in the shared stash tab 2",
            "delete the ber from my character",
            "delete the lore from my character",
            "remove the soj from my sorc",
            "remove my lore from my head",
            "delete the ethereal lore",
            "delete the corrupted shako",
            "delete the corrupted barbarian's ear",
            "remove the lore helm",
            "delete my 4 socket monarch",
            "delete my 4 socket monarch in my stash",
            "delete the jewel of fervor",
            "delete the ber and my lore",
            "delete my lore and my boots",
            "make me a shako not ethereal",
        ):
            with self.subTest(request):
                self.assertEqual(self.read(request), [])


if __name__ == "__main__":
    unittest.main()
