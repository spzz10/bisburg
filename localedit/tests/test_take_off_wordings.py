"""A chat request that takes a worn item off ("take the helm off") moves that item, to the inventory or to the place
the request names, whatever command the model wrote for it. Nothing is deleted or made."""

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
LORE, BOOTS, GLOVES = ("head",), ("feet",), ("gloves",)
RINGS = ("right ring", "left ring")
SHAKO = {"do": "give", "item": "shako"}
ASK = {"do": "ask", "question": "?"}


def remove(*items: str) -> list[dict]:
    return [{"do": "remove", "item": i} for i in items]


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class TakeOffPlans(unittest.TestCase):
    """The plans only: nothing is written, so one sandbox does for all."""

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
        items = cls.box.mgr.run("items", {"owner": WHO})["items"]
        cls.worn = {
            i["where"].removeprefix("equipped "): i["key"]
            for i in items
            if i["where"].startswith("equipped ")
        }

    def read(self, request: str, cmds: list[dict]):
        cmds = [dict(c) for c in cmds]
        return engine._read(self.rv, request, WHO, True, self.chars, cmds, {}).result

    def steps(self, request: str, cmds: list[dict]) -> list:
        plan = self.read(request, cmds)
        self.assertEqual([a.question for a in plan.asks], [])
        return plan.steps

    def moves(
        self, request: str, cmds: list[dict], slots: tuple, where="inventory", more=()
    ) -> None:
        """The plan moves what is worn in `slots` to `where`; `more`: the ops of its other steps."""
        with self.subTest(request, cmds=cmds):
            steps = self.steps(request, cmds)
            moved = [s.args for s in steps if s.op == "item_move"]
            self.assertEqual(
                sorted(a["key"] for a in moved), sorted(self.worn[s] for s in slots)
            )
            self.assertEqual({(a["owner"], a["where"]) for a in moved}, {(WHO, where)})
            self.assertEqual(
                [s.op for s in steps if s.op != "item_move"], list(more), "other steps"
            )

    def test_one_item(self):
        for request in (
            "take the lore off",
            "take lore off",
            "take that lore off",
            "can you take the lore off please",
            "i want to take the lore off",
            "take the lore off for me",
            "take the lore off my head",
        ):
            self.moves(request, remove("lore"), LORE)
        self.moves("take the helm off", remove("helm"), LORE)
        self.moves("take the grim tread off", remove("grim tread"), BOOTS)

    def test_more_items(self):
        self.moves("take both rings off", remove("ring"), RINGS)
        self.moves("take the rings off", remove("rings"), RINGS)
        two = remove("lore", "grim tread")
        self.moves("take the lore and the grim tread off", two, LORE + BOOTS)
        two = remove("lore", "boots")
        self.moves("take the lore off and take the boots off", two, LORE + BOOTS)

    def test_another_clause(self):
        new, level = ("forge_item",), ("set_level",)
        to_80 = [{"do": "level", "level": 80}]
        for det in ("the", "my"):
            request = f"take {det} lore off and give me a shako"
            self.moves(request, [*remove("lore"), SHAKO], LORE, more=new)
            request = f"take {det} gloves off and level me to 80"
            self.moves(request, remove("gloves") + to_80, GLOVES, more=level)

    def test_the_place_named(self):
        for request, items, slots, where in (
            ("take the lore off and put it in my stash", ["lore"], LORE, "stash"),
            ("take the lore off and stash it", ["lore"], LORE, "stash"),
            ("unequip my helm and put it in my stash", ["helm"], LORE, "stash"),
            ("take off my boots and put them in the cube", ["boots"], BOOTS, "cube"),
            (
                "take off my lore and boots and put them in my stash",
                ["lore", "boots"],
                LORE + BOOTS,
                "stash",
            ),
        ):
            self.moves(request, remove(*items), slots, where)

    def test_other_commands(self):
        for cmd in ({"do": "give", "item": "lore"}, {"do": "equip", "item": "lore"}):
            self.moves("take the lore off", [cmd], LORE)
        self.moves("take the lore off", [ASK], LORE)

    def test_a_question_about_more_than_the_item_stays(self):
        plan = self.read("take the lore off and level me to 80", [ASK])
        self.assertNotEqual([s.op for s in plan.steps], ["item_move"])

    # ------------------------------------------------------------ as before
    def test_moves_as_before(self):
        for request in (
            "take my lore off",
            "take off my lore",
            "take off lore",
            "unequip lore",
            "unequip the lore",
            "taking off my lore",
        ):
            self.moves(request, remove("lore"), LORE)
        for request in (
            "take off my rings",
            "take off both rings",
            "take off the rings",
        ):
            self.moves(request, remove("ring"), RINGS)
        two = remove("lore", "grim tread")
        self.moves("take my lore and grim tread off", two, LORE + BOOTS)

    def test_deletes(self):
        for request, item in (
            ("delete the lore", "lore"),
            ("remove the lore", "lore"),
            ("remove my helm", "helm"),
            ("get rid of the lore", "lore"),
            ("take away my lore", "lore"),
            ("trash my helm", "helm"),
            ("take the lore off and delete it", "lore"),
        ):
            with self.subTest(request):
                (step,) = self.steps(request, remove(item))
                self.assertEqual(
                    (step.op, step.args["key"]), ("item_remove", self.worn["head"])
                )

    def test_not_the_item_taken_off(self):
        for what in ("ethereal", "sockets"):
            plan = self.read(f"take the {what} off my lore", remove("lore"))
            self.assertEqual(plan.steps, [])
            self.assertEqual(len(plan.asks), 1)

    def test_not_items(self):
        level = [{"do": "level", "level": 70}]
        (step,) = self.steps("take 5 levels off", level)
        self.assertEqual((step.op, step.args["level"]), ("set_level", 70))
        stats = [{"do": "stats", "strength": 20, "lower": True}]
        (step,) = self.steps("take 20 points off strength", stats)
        self.assertEqual((step.op, step.args["lower"]), ("respec", {"strength": 20}))

    def test_the_mercenary(self):
        for request in ("take the helm off my merc", "take off my merc's helm"):
            with self.subTest(request):
                plan = self.read(request, remove("helm"))
                self.assertEqual(plan.steps, [])
                (ask,) = plan.asks
                self.assertIn("Drag it off in the Character tab", ask.question)


class ReadTakeOff(unittest.TestCase):
    """The text alone."""

    def test_item_and_place(self):
        for request, want in (
            ("take the lore off", ("lore", "inventory")),
            ("take lore off", ("lore", "inventory")),
            ("taking my lore off", ("lore", "inventory")),
            ("take off lore", ("lore", "inventory")),
            ("un-equip that lore", ("lore", "inventory")),
            ("remove and keep my lore", ("lore", "inventory")),
            ("take off all my rings", ("rings", "inventory")),
            ("take both rings off", ("rings", "inventory")),
            ("take the lore off for me", ("lore", "inventory")),
            ("take the helm off of my merc", ("helm", "inventory")),
            ("take off my merc's helm", ("merc's helm", "inventory")),
            ("take the lore off my head and stash it", ("lore", "stash")),
            ("take the lore off, put it in the cube", ("lore", "cube")),
            ("unequip lore and leave it in my inv", ("lore", "inventory")),
            ("unequip lore and put it in the shared stash", ("lore", "shared stash")),
            ("take off my lore and boots", ("lore and boots", "inventory")),
            ("take off my lore, boots and belt", ("lore, boots and belt", "inventory")),
            ("take off my lore and give me a shako", ("lore", "inventory")),
            ("take off my lore then level me to 80", ("lore", "inventory")),
            ("take the lore off, level me to 80", ("lore", "inventory")),
            (
                "take off my lore and stash it and give me a shako",
                ("lore", "stash"),
            ),
            (
                "take my torch out of the cube and take the boots off",
                ("boots", "inventory"),
            ),
        ):
            with self.subTest(request):
                self.assertEqual(places.read_take_off(request), want)

    def test_none(self):
        for request in (
            "take off",
            "take the off",
            "take 5 levels off",
            "take 20 points off strength",
            "take some points off strength",
            "take the gold off my merc",
            "take the sockets off my lore",
            "take off my skills",
            "take a shako off the ground",
            "take it off",
            "take the one with the most life of all off",
            "take away my lore",
            "remove my lore",
            "put my lore in my stash",
        ):
            with self.subTest(request):
                self.assertIsNone(places.read_take_off(request))


if __name__ == "__main__":
    unittest.main()
