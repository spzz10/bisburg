"""A chat request that moves an item and goes on after it ("move my amulet to my stash and make me level 90") moves
that item to the place its own clause names, whatever the other clauses do. Nothing is deleted."""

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
KEY = "key of terror"
SHAKO = {"do": "give", "item": "shako"}
TO_90 = {"do": "level", "level": 90}
ASK = {"do": "ask", "question": "?"}
NEW, LEVEL = ("forge_item",), ("set_level",)


def remove(*items: str) -> list[dict]:
    return [{"do": "remove", "item": i} for i in items]


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class MoveBeforeOtherClause(unittest.TestCase):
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

    def read(self, request: str, cmds: list[dict]):
        cmds = [dict(c) for c in cmds]
        return engine._read(self.rv, request, WHO, True, self.chars, cmds, {}).result

    def plans(self, request: str, cmds: list[dict], moved: dict, more=()) -> None:
        """The plan moves each slot of `moved` to its place; `more`: the ops of its other steps."""
        with self.subTest(request):
            plan = self.read(request, cmds)
            self.assertEqual([a.question for a in plan.asks], [])
            self.assertEqual(
                sorted(
                    (s.args["key"], s.args["where"])
                    for s in plan.steps
                    if s.op == "item_move"
                ),
                sorted((self.at[s], w) for s, w in moved.items()),
            )
            self.assertEqual(
                [s.op for s in plan.steps if s.op != "item_move"], list(more)
            )

    def test_another_clause_follows(self):
        amulet, stash = remove("amulet"), {"neck": "stash"}
        for request in (
            "move my amulet to my stash and make me level 90",
            "move my amulet to my stash, make me level 90",
            "move my amulet to my stash then make me level 90",
            "put my amulet in my stash and make me level 90",
            "stash my amulet and make me level 90",
        ):
            self.plans(request, [*amulet, TO_90], stash, LEVEL)
        request = "move my amulet to my stash and give me a shako"
        self.plans(request, [*amulet, SHAKO], stash, NEW)
        request = "make me level 90, move my amulet to my stash and give me a shako"
        self.plans(request, [TO_90, *amulet, SHAKO], stash, LEVEL + NEW)
        request = "move my amulet and boots to my stash and make me level 90"
        both = {"neck": "stash", "feet": "stash"}
        self.plans(request, [*remove("amulet", "boots"), TO_90], both, LEVEL)

    def test_two_destinations(self):
        two = remove("amulet", "boots")
        moved = {"neck": "stash", "feet": "cube"}
        for request in (
            "move my amulet to my stash and my boots to the cube",
            "move my amulet to my stash and the boots to the cube",
            "move my amulet to my stash and move my boots to the cube",
            "put my amulet in my stash and my boots in the cube",
        ):
            self.plans(request, two, moved)
        request = "move my amulet to my stash, my boots to the cube and make me 90"
        self.plans(request, [*two, TO_90], moved, LEVEL)
        request = "take off my helm and move my amulet to my stash"
        moved = {"head": "inventory", "neck": "stash"}
        self.plans(request, remove("helm", "amulet"), moved)

    def test_named_source(self):
        request = f"move the {KEY} from my stash to my cube and make me level 90"
        self.plans(request, [*remove(KEY), TO_90], {"key": "cube"}, LEVEL)
        request = f"move my amulet to my stash and the {KEY} from my stash to my cube"
        moved = {"neck": "stash", "key": "cube"}
        self.plans(request, remove("amulet", KEY), moved)

    def test_stash_it(self):
        request = "stash my amulet and give me a shako"
        self.plans(request, [*remove("amulet"), SHAKO], {"neck": "stash"}, NEW)
        request = "stash my amulet and boots"
        both = {"neck": "stash", "feet": "stash"}
        self.plans(request, remove("amulet", "boots"), both)

    def test_as_before(self):
        amulet, stash = remove("amulet"), {"neck": "stash"}
        self.plans("move my amulet to my stash", amulet, stash)
        request = "level 90 and move my amulet to the stash"
        self.plans(request, [TO_90, *amulet], stash, LEVEL)
        for det in ("a", "the"):
            request = f"put {det} shako in my stash and make me level 90"
            cmds = [{**SHAKO, "where": "stash"}, TO_90]
            self.plans(request, cmds, {}, NEW + LEVEL)
        ber = {"do": "give", "item": "ber rune", "where": "stash"}
        request = "drop a ber in my stash then make me 90"
        self.plans(request, [ber, TO_90], {}, ("item_add", *LEVEL))
        # only the item its clause names is moved
        request = "move my amulet to my stash and remove my boots"
        self.plans(request, remove("amulet", "boots"), stash, ("item_remove",))
        # the move alone is no answer to all of it
        request = "move my amulet to my stash and make me level 90"
        self.assertEqual(self.read(request, [ASK]).steps, [])


class Reader(unittest.TestCase):
    def test_moves(self):
        for text, want in (
            (
                "move my amulet to my stash and my boots to the cube",
                [("amulet", None, "stash"), ("boots", None, "cube")],
            ),
            (  # folded: no comma
                "move my amulet to my stash my boots from my inventory to the cube",
                [("amulet", None, "stash"), ("boots", "inventory", "cube")],
            ),
            (
                "move my amulet to my stash and put a shako in my cube",
                [("amulet", None, "stash"), ("shako", None, "cube")],
            ),
        ):
            with self.subTest(text):
                got = [(m.item, m.source, m.dest) for m in places.read_moves(text)]
                self.assertEqual(got, want)
        sure = places.read_own_moves(
            "move my amulet to my stash and put a shako in my cube"
        )
        self.assertEqual([m.item for m in sure], ["amulet"])


if __name__ == "__main__":
    unittest.main()
