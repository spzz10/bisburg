"""A command's item text that carries the place ("shako in my stash") plans the same as the bare name: the copy
lying there, never the worn one."""

from __future__ import annotations

import random
import unittest

from localedit import engine, places
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO, SHARED = "Ninety", "shared"
NAMES = "needs a whole table set (string.tbl)"
SHAKO = "uap"
ITEM = "shako in my stash"
ITEMS = (
    "shako",
    ITEM,
    "the shako in my stash",
    "shako in stash",
    "shako from my stash",
)
ASK = {"do": "ask", "question": "Which one?"}


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class ItemTextPlace(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.mgr.run("set_stats", {"name": WHO, "strength": 200})
        self.write("equip a shako", {"do": "equip", "item": "shako"})
        self.give("stash")

    def give(self, where: str) -> None:
        cmd = {"do": "give", "item": "shako", "where": where}
        self.write(f"give me a shako in my {where}", cmd)

    def read(self, request: str, cmd: dict):
        rv = Resolver(self.mgr)
        return engine._read(
            rv, request, WHO, True, rv.characters(), [dict(cmd)], {}
        ).result

    def write(self, request: str, cmd: dict) -> None:
        for s in self.steps(request, cmd):
            random.seed(s.seed)
            try:
                self.mgr.run(s.op, s.args)
            finally:
                random.seed()

    def steps(self, request: str, cmd: dict) -> list:
        plan = self.read(request, cmd)
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertTrue(plan.steps)
        return plan.steps

    def keys(self, owner: str = WHO) -> dict:
        """{place: key of the shako there}"""
        return {
            i["where"].split()[0]: i["key"]
            for i in self.mgr.run("items", {"owner": owner})["items"]
            if i["code"].strip() == SHAKO
        }

    def only(self, op: str, key: str, request: str, cmd: dict):
        (step,) = self.steps(request, cmd)
        self.assertEqual((step.op, step.args["key"]), (op, key))
        return step

    def test_delete(self):
        key = self.keys()["stash"]
        for request in (
            "delete the shako in my stash",
            "delete the shako from my stash",
            "remove the shako in my stash please",
        ):
            for cmd in (*({"do": "remove", "item": i} for i in ITEMS), ASK):
                with self.subTest(request, cmd=cmd):
                    self.only("item_remove", key, request, cmd)

    def test_delete_from_the_shared_stash(self):
        self.give("shared stash")
        (key,) = self.keys(SHARED).values()
        for item in ("shako", "shako in the shared stash", "shako in shared stash"):
            with self.subTest(item):
                step = self.only(
                    "item_remove",
                    key,
                    "delete the shako in the shared stash",
                    {"do": "remove", "item": item},
                )
                self.assertEqual(step.args["owner"], SHARED)
                self.assertIn("from the shared stash (tab 1)", step.line)

    def test_edit_and_corrupt(self):
        key = self.keys()["stash"]
        for request, cmd in (
            ("make the shako in my stash ethereal", {"do": "edit", "ethereal": True}),
            (
                "corrupt the shako in my stash with +1 skills",
                {"do": "corrupt", "outcome": "+1 skills"},
            ),
        ):
            with self.subTest(request):
                bare, placed = (
                    self.steps(request, {**cmd, "item": i}) for i in ("shako", ITEM)
                )
                self.assertEqual(placed[0].args["key"], key)
                self.assertEqual(
                    [(s.op, s.args, s.line) for s in placed],
                    [(s.op, s.args, s.line) for s in bare],
                )

    def test_move(self):
        key = self.keys()["stash"]
        for cmd in (
            {"do": "remove", "item": ITEM},
            {"do": "give", "item": ITEM, "where": "inventory"},
            {"do": "equip", "item": ITEM},
        ):
            with self.subTest(cmd["do"]):
                request = "move the shako in my stash to my inventory"
                step = self.only("item_move", key, request, cmd)
                self.assertEqual(step.args["where"].split(":")[0], "inventory")

    def test_copy_and_equip(self):
        for do in ("copy", "equip"):
            with self.subTest(do):
                bare, placed = (
                    self.steps(f"{do} the shako in my stash", {"do": do, "item": i})
                    for i in ("shako", ITEM)
                )
                self.assertEqual(
                    [(s.op, s.args, s.line) for s in placed],
                    [(s.op, s.args, s.line) for s in bare],
                )


class SplitSource(unittest.TestCase):
    """The text alone."""

    def test_split(self):
        for text, want in (
            ("shako in my stash", ("shako", "stash")),
            ("Shako from the shared stash", ("Shako", "shared stash")),
            ("shako in stash", ("shako", "stash")),
            ("shako out of my cube", ("shako", "cube")),
        ):
            with self.subTest(text):
                self.assertEqual(places.split_source(text), want)

    def test_not_split(self):
        for text in (
            "shako",
            "horadric cube",
            "key of hate",
            "ber in the shako in my stash",
            "shako in my stash and the arachnid mesh in my cube",
        ):
            with self.subTest(text):
                self.assertEqual(places.split_source(text), (text, None))


if __name__ == "__main__":
    unittest.main()
