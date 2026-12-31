"""A chat request that deletes one item and takes off, takes out or moves another ("take my lore off and delete the
grim tread") deletes only the item its delete clause names; the other one is moved. A pronoun after the move ("take
off my lore and destroy it") still deletes that item."""

from __future__ import annotations

import unittest

from localedit import engine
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
KEY = "key of terror"


def remove(*items: str) -> list[dict]:
    return [{"do": "remove", "item": i} for i in items]


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class DeleteBesideMove(unittest.TestCase):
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
        cls.at = {
            i["where"].removeprefix("equipped "): i["key"]
            for i in items
            if i["where"].startswith("equipped ")
        }
        (cls.at["key"],) = [
            i["key"]
            for i in items
            if KEY in i["name"].lower() and i["where"].split()[0] == "stash"
        ]

    def steps(self, request: str, cmds: list[dict]) -> list:
        cmds = [dict(c) for c in cmds]
        plan = engine._read(self.rv, request, WHO, True, self.chars, cmds, {}).result
        self.assertEqual([a.question for a in plan.asks], [])
        return plan.steps

    def plans(
        self, request: str, cmds: list[dict], moved: dict, removed: tuple
    ) -> None:
        """The plan moves each slot of `moved` to its place and deletes the items in `removed`, nothing else."""
        with self.subTest(request):
            steps = self.steps(request, cmds)
            self.assertEqual(
                sorted(
                    (s.args["key"], s.args["where"])
                    for s in steps
                    if s.op == "item_move"
                ),
                sorted((self.at[s], w) for s, w in moved.items()),
            )
            self.assertEqual(
                sorted(s.args["key"] for s in steps if s.op == "item_remove"),
                sorted(self.at[s] for s in removed),
            )
            self.assertEqual(
                {s.op for s in steps} - {"item_move", "item_remove"}, set()
            )

    def test_moves_one_deletes_the_other(self):
        two = remove("lore", "grim tread")
        for request, cmds, moved in (
            ("take my lore off and delete the grim tread", two, {"head": "inventory"}),
            ("delete the grim tread and take my lore off", two, {"head": "inventory"}),
            ("take off my lore, then delete my grim tread", two, {"head": "inventory"}),
            (
                "take the key of terror out of my stash and delete the grim tread",
                remove(KEY, "grim tread"),
                {"key": "inventory"},
            ),
            ("take my lore off. delete the grim tread", two, {"head": "inventory"}),
            (
                "put my lore in my stash and delete the grim tread",
                two,
                {"head": "stash"},
            ),
            (
                "delete the grim tread and move my lore to my stash",
                two,
                {"head": "stash"},
            ),
            (
                "delete the grim tread and pull the key of terror out of my stash",
                remove("grim tread", KEY),
                {"key": "inventory"},
            ),
        ):
            self.plans(request, cmds, moved, ("feet",))

    def test_list_on_the_delete_side(self):
        self.plans(
            "take my lore off and delete my boots and gloves",
            remove("lore", "boots", "gloves"),
            {"head": "inventory"},
            ("feet", "gloves"),
        )

    def test_deletes_only(self):
        for request, cmds, removed in (
            ("take off my lore and destroy it", remove("lore"), ("head",)),
            ("take my lore off and delete it", remove("lore"), ("head",)),
            (
                "take the key of terror out of my stash and delete it",
                remove(KEY),
                ("key",),
            ),
            ("delete my lore and my boots", remove("lore", "boots"), ("head", "feet")),
            ("delete the lore i took off", remove("lore"), ("head",)),
            (
                "take off my lore and boots and delete both of them",
                remove("lore", "boots"),
                ("head", "feet"),
            ),
            ("take my lore off and throw it away", remove("lore"), ("head",)),
            (
                "take my lore off and delete my boots and that lore",
                remove("lore", "boots"),
                ("head", "feet"),
            ),
        ):
            self.plans(request, cmds, {}, removed)
        # which of the two rings goes is asked, as for any delete of "rings": none is moved
        request = "take my rings off and trash them"
        cmds = remove("rings")
        plan = engine._read(self.rv, request, WHO, True, self.chars, cmds, {}).result
        self.assertEqual([s.op for s in plan.steps if s.op == "item_move"], [])
        self.assertEqual(len(plan.asks), 1)


if __name__ == "__main__":
    unittest.main()
