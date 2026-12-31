"""A delete that names a place none of the copies lies in ("delete the shako in my inventory" with one worn and one in
the cube) asks which copy goes, as "delete my shako" does. It never quietly deletes the worn one."""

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
NAMES = "needs a whole table set (string.tbl)"
SHAKO = "Harlequin Crest (Shako)"
REMOVE = {"do": "remove", "item": "shako"}


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class DeletePlaceWithoutCopy(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.mgr.run("set_stats", {"name": WHO, "strength": 200})

    def read(self, request: str, *cmds: dict):
        rv = Resolver(self.mgr)
        return engine._read(
            rv, request, WHO, True, rv.characters(), [dict(c) for c in cmds], {}
        ).result

    def write(self, request: str, cmd: dict) -> None:
        plan = self.read(request, cmd)
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertTrue(plan.steps)
        for s in plan.steps:
            self.mgr.run(s.op, s.args)

    def wear(self) -> None:
        cmd = {"do": "equip", "item": "shako", "rolls": "perfect"}
        self.write("equip a perfect shako", cmd)

    def give(self, where: str) -> None:
        cmd = {"do": "give", "item": "shako", "rolls": "perfect", "where": where}
        self.write(f"give me a perfect shako in my {where}", cmd)

    def key(self, place: str) -> str:
        """The key of the shako in `place`."""
        (key,) = [
            i["key"]
            for i in self.mgr.run("items", {"owner": WHO})["items"]
            if i["name"] == SHAKO and i["where"].split()[0] == place
        ]
        return key

    def test_no_copy_there_asks(self):
        self.wear()
        self.give("cube")
        ber = {"do": "give", "item": "ber rune", "where": "stash"}
        for request, *more in (
            (
                "delete my shako",
            ),  # names no place: the question the others must give too
            ("delete the shako in my stash",),
            ("delete the shako in my inventory",),
            ("delete the shako from my bag",),
            ("delete my shako and put a ber in my stash", ber),
        ):
            with self.subTest(request):
                plan = self.read(request, REMOVE, *more)
                self.assertNotIn("item_remove", [s.op for s in plan.steps])
                (ask,) = plan.asks
                self.assertEqual(
                    ask.question, f"{WHO} has 2 of {SHAKO}. Which one should go?"
                )
                self.assertEqual(len(ask.choices), 2)

    def test_the_copy_there_goes(self):
        self.wear()
        self.give("cube")
        plan = self.read("delete the shako in my cube", REMOVE)
        self.assertEqual(plan.asks, [])
        (step,) = plan.steps
        self.assertEqual((step.op, step.args["key"]), ("item_remove", self.key("cube")))
        self.assertEqual(
            step.line, f"Delete {SHAKO} from {WHO}'s cube (a backup is kept)"
        )

    def test_the_only_copy_goes(self):
        self.wear()
        plan = self.read("delete the shako in my stash", REMOVE)
        self.assertEqual(plan.asks, [])
        (step,) = plan.steps
        self.assertEqual(
            (step.op, step.args["key"]), ("item_remove", self.key("equipped"))
        )

    def test_none_worn_any_one_goes(self):
        self.give("stash")
        self.give("cube")
        plan = self.read("delete the shako in my inventory", REMOVE)
        self.assertEqual(plan.asks, [])
        self.assertEqual([s.op for s in plan.steps], ["item_remove"])


if __name__ == "__main__":
    unittest.main()
