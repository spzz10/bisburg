"""A chat request that takes an item out of a place ("take the key of terror out of my stash") moves the copy lying
there, to the inventory or to the place the request names. Nothing is deleted or made."""

from __future__ import annotations

import random
import unittest

from localedit import engine, ground, places
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO, SORC, NINETY = "PaladinHammerdi", "Phasinghydravid", "Ninety"
NAMES = "needs a whole table set (string.tbl)"
KEY = "key of terror"
ASK = {"do": "ask", "question": "?"}
TO_INVENTORY = (
    "take the key of terror out of my stash",
    "take my key of terror out of my stash",
    "get the key of terror out of my stash",
    "take the key of terror from my stash",
    "pull the key of terror out of the stash",
    "take the key of terror out of my stash and put it in my inventory",
    "take the key of terror from my stash to my inventory",
)
TO_CUBE = "take the key of terror out of my stash and put it in the cube"


def remove(item: str) -> dict:
    return {"do": "remove", "item": item}


class Plans(unittest.TestCase):
    """The plans only: nothing is written after the setup, so one sandbox does for a class."""

    who = WHO

    @classmethod
    def setUpClass(cls) -> None:
        cls.box = Sandbox()
        cls.box.setUp()
        cls.addClassCleanup(cls.box.tearDown)
        cls.fill()
        cls.rv = Resolver(cls.box.mgr)
        cls.chars = cls.rv.characters()

    @classmethod
    def fill(cls) -> None:
        for f in cls.box.save.glob("*.d2s"):  # the other characters only cost time
            if f.stem not in (WHO, SORC):
                f.unlink()

    @classmethod
    def key(cls, name: str, place: str) -> str:
        """The key of the one item called `name` in `place`."""
        (key,) = [
            i["key"]
            for i in cls.box.mgr.run("items", {"owner": cls.who})["items"]
            if name in i["name"].lower() and i["where"].split()[0] == place
        ]
        return key

    def read(self, request: str, *cmds: dict, who: str = ""):
        cmds = [dict(c) for c in cmds]
        return engine._read(
            self.rv, request, who or self.who, True, self.chars, cmds, {}
        ).result

    def facts(self, request: str, *cmds: dict, who: str = "") -> tuple:
        plan = self.read(request, *cmds, who=who)
        return [(s.op, s.args) for s in plan.steps], [a.question for a in plan.asks]

    def moves(self, request: str, cmd: dict, key: str, where: str) -> None:
        """The plan is the one move of the item `key` to `where`."""
        with self.subTest(request, do=cmd["do"]):
            args = {"owner": self.who, "key": key, "where": where}
            self.assertEqual(self.facts(request, cmd), ([("item_move", args)], []))


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class OneCopy(Plans):
    def test_moves(self):
        key = self.key(KEY, "stash")
        for request in TO_INVENTORY:
            self.moves(request, remove(KEY), key, "inventory")
        self.moves(TO_CUBE, remove(KEY), key, "cube")

    def test_no_second_one_is_made(self):
        key = self.key(KEY, "stash")
        for request, where in ((TO_INVENTORY[0], "inventory"), (TO_CUBE, "cube")):
            for cmd in ({"do": "give", "item": KEY, "where": where}, ASK):
                self.moves(request, cmd, key, where)

    def test_beside_another_change(self):
        """The key is moved and the rest is done too."""
        key = self.key(KEY, "stash")
        first = TO_INVENTORY[0]
        for more, cmd, op in (
            ("level me to 95", {"do": "level", "level": 95}, "set_level"),
            ("take the horadric cube out of my inventory", remove("horadric cube"), ""),
        ):
            with self.subTest(more):
                steps, _ = self.facts(f"{first} and {more}", remove(KEY), cmd)
                self.assertEqual(steps[0][0], "item_move")
                self.assertEqual(steps[0][1]["key"], key)
                self.assertEqual([o for o, _ in steps[1:]], [op] if op else [])

    def test_a_delete_stays_one(self):
        key = self.key(KEY, "stash")
        for request in (
            "remove the key of terror from my stash",
            "delete the key of terror in my stash",
            "take the key of terror out of my stash and delete it",
            "get rid of the key of terror out of my stash",
        ):
            with self.subTest(request):
                ((op, args),), asks = self.facts(request, remove(KEY))
                self.assertEqual((op, args["key"], asks), ("item_remove", key, []))

    def test_already_there(self):
        steps, asks = self.facts(
            "take the horadric cube out of my inventory", remove("horadric cube")
        )
        self.assertEqual(steps, [])
        self.assertEqual(asks, [f"Horadric Cube is already in {WHO}'s inventory."])

    def test_not_a_place(self):
        lower = {
            "do": "skills",
            "skills": [{"skill": "blizzard", "points": 3}],
            "lower": True,
        }
        steps, asks = self.facts("take 3 out of blizzard", lower, who=SORC)
        self.assertEqual(steps, [])
        self.assertEqual(
            asks,
            [f"{SORC}'s skills are already that: Blizzard 0 (nothing to take off)."],
        )
        steps, asks = self.facts("take the runes out of my lore", remove("lore"))
        self.assertEqual(steps, [])
        self.assertEqual(len(asks), 1)
        self.assertIn("Nothing is deleted", asks[0])


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class WornAndStashed(Plans):
    """A perfect Shako worn, a low one in the stash."""

    who = NINETY

    @classmethod
    def fill(cls) -> None:
        mgr = cls.box.mgr
        for f in cls.box.save.glob("*.d2s"):
            f.unlink()
        mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        mgr.run("new_character", {"name": NINETY, "char_class": "Paladin", "level": 90})
        mgr.run("set_stats", {"name": NINETY, "strength": 200})
        shako = {"item": "shako"}
        for request, cmd in (
            ("equip a perfect shako", {"do": "equip", "rolls": "perfect"}),
            (
                "give me a low roll shako in my stash",
                {"do": "give", "rolls": "low", "where": "stash"},
            ),
        ):
            rv = Resolver(mgr)
            cmds = [{**cmd, **shako}]
            plan = engine._read(
                rv, request, NINETY, True, rv.characters(), cmds, {}
            ).result
            for s in plan.steps:
                random.seed(s.seed)
                try:
                    mgr.run(s.op, s.args)
                finally:
                    random.seed()

    def test_the_stashed_one_moves(self):
        key = self.key("shako", "stash")
        self.assertNotEqual(key, self.key("shako", "equipped"))
        request = "take the shako out of my stash"
        self.moves(request, remove("shako"), key, "inventory")
        self.moves(f"{request} and put it in the cube", remove("shako"), key, "cube")

    def test_wearing_it_is_no_move_to_the_inventory(self):
        equip = {"do": "equip", "item": "shako"}
        request = "take the shako out of my stash and equip it"
        steps, _ = self.facts(request, equip)
        self.assertNotIn("inventory", [a.get("where") for _, a in steps])
        self.assertIn(self.key("shako", "stash"), [a.get("key") for _, a in steps])

    def test_none_there_as_a_move_says(self):
        for out, move in (
            (
                "take the shako out of the cube",
                "move the shako from my cube to my inventory",
            ),
            (
                "take the shako out of the shared stash",
                "move the shako from the shared stash to my inventory",
            ),
        ):
            with self.subTest(out):
                self.assertEqual(
                    self.facts(out, remove("shako")), self.facts(move, remove("shako"))
                )


class Reader(unittest.TestCase):
    """The text alone."""

    def test_read(self):
        for text, *want in (
            ("take the lore out of my stash", "lore", "stash", "inventory"),
            ("taking his lore from the bag to the cube", "lore", "inventory", "cube"),
            ("grab lore from shared stash", "lore", "shared stash", "inventory"),
            ("get that lore out of the cube", "lore", "cube", "inventory"),
            ("pull my lore out of my inv and stash it", "lore", "inventory", "stash"),
            ("take lore out of my cube and leave it in my bag", "lore", "cube")
            + ("inventory",),
            ("take my torch and anni out of my stash into the shared stash",)
            + ("torch and anni", "stash", "shared stash"),
        ):
            with self.subTest(text):
                (m,) = places.read_take_outs(text)
                self.assertEqual([m.item, m.source, m.dest, m.sure], [*want, True])
                self.assertEqual(ground.move_request(text), (m.item, m.dest))

    def test_not_taken_out(self):
        for text in (
            "take the runes out of my lore",
            "take 3 out of blizzard",
            "take the torch from my sorc",
            "get the lore from my stash",
            "remove the lore from my stash",
            "get rid of the lore out of my stash",
            "take a lore out of my stash",
            "take an amulet out of my stash",
            "take 2 bers out of my stash",
            "take the gold out of my stash",
            "take the ber out of the lore out of my stash",
            "take the ber in the lore out of my stash",
            "take the one two three four five six out of my stash",
            "take out of my stash",
        ):
            with self.subTest(text):
                self.assertEqual(places.read_take_outs(text), [])
                self.assertEqual(places.read_moves(text), [])

    def test_moves(self):
        text = "move my torch to the cube and take the lore out of my stash and put my anni in the cube"
        got = places.read_moves(text)
        self.assertEqual(
            [(m.item, m.source, m.dest) for m in got],
            [
                ("torch", None, "cube"),
                ("lore", "stash", "inventory"),
                ("anni", None, "cube"),
            ],
        )
        lore = got[1]
        self.assertEqual(lore.said, "lore out of my stash")
        self.assertEqual(text[: lore.at].rsplit(" and ", 1)[1], "take the " + lore.said)
        first = len(text[: lore.at].split()) - len(lore.said.split())
        self.assertEqual(text.split()[first], "lore")

    def test_destinations_as_before(self):
        for text, dest, *move in (
            ("put my shako in the shared stash", True, "shako", None)
            + ("shared stash", "shako", 13, True),
            ("move the shako in my stash to my inventory", False, "shako", "stash")
            + ("inventory", "shako in my stash", 27, True),
            ("put a ber in the shako in the shared stash", False, "ber in the shako")
            + (None, "shared stash", "ber in the shako", 23, False),
        ):
            with self.subTest(text):
                mv = places.read_move(text)
                self.assertEqual(mv, places.Move(*move))
                self.assertIs(places.is_destination(text, mv.at, len(text)), dest)


if __name__ == "__main__":
    unittest.main()
