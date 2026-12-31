"""A chat request that calls an item the mercenary's ("delete my merc's weapon") never acts on the character's own,
and a mercenary named elsewhere in the request does not redirect a command about the character's item."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import engine, rehearse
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
REVIVE = {"do": "merc", "revive": True}


def remove(item: str) -> dict:
    return {"do": "remove", "item": item}


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class MercItemPlans(unittest.TestCase):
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
        run = cls.box.mgr.run
        cls.worn = {
            i["where"].removeprefix("equipped "): i["key"]
            for i in run("items", {"owner": WHO})["items"]
            if i["where"].startswith("equipped ")
        }
        cls.merc = run("show", {"name": WHO, "section": "mercenary"})["mercenary"]
        cls.insight = next(
            i["key"] for i in cls.merc["items"] if i["name"].startswith("Insight")
        )

    def read(self, request: str, *cmds: dict):
        cmds = [dict(c) for c in cmds]
        return engine._read(self.rv, request, WHO, True, self.chars, cmds, {}).result

    def asks(self, request: str, item: str, says: str) -> None:
        with self.subTest(request):
            plan = self.read(request, remove(item))
            self.assertEqual(plan.steps, [])
            self.assertIn(says, " ".join(a.question for a in plan.asks))

    def asks_only(self, request: str, *cmds: dict) -> None:
        """The weapon is Insight, and no step takes the character's own."""
        with self.subTest(request):
            plan = self.read(request, *cmds)
            taken = [s.args.get("key") for s in plan.steps]
            self.assertNotIn(self.worn["right hand"], taken)
            self.assertIn("Insight", " ".join(a.question for a in plan.asks))

    def deletes(self, request: str, slot: str, *cmds: dict) -> list[str]:
        """The one item deleted is what the character wears in `slot`; the ops of the other steps."""
        plan = self.read(request, *cmds)
        self.assertEqual([a.question for a in plan.asks], [], request)
        gone = [s.args["key"] for s in plan.steps if s.op == "item_remove"]
        self.assertEqual(gone, [self.worn[slot]], request)
        return [s.op for s in plan.steps if s.op != "item_remove"]

    def test_the_mercenarys_item_is_not_deleted_or_moved(self):
        for request in (
            "delete my merc's weapon",
            "delete my mercs weapon",
            "delete the weapon my merc has",
            "remove the weapon from my mercenary",
            "unequip my merc's weapon",
        ):
            self.asks(request, "weapon", "Insight")
        for item in ("shield", "sword", "grim tread"):
            self.asks(
                f"delete my merc's {item}",
                item,
                f'mercenary has no item matching "{item}"',
            )
        self.asks("take off my merc's rings", "rings", "mercenary has no item")

    def test_copy_and_edit(self):
        sword = self.worn["right hand"]
        plan = self.read("copy my merc's weapon", {"do": "copy", "item": "weapon"})
        self.assertNotIn(sword, [s.args.get("key") for s in plan.steps])
        edit = {"do": "edit", "item": "weapon", "ethereal": True}
        plan = self.read("make my merc's weapon ethereal", edit)
        self.assertTrue(plan.steps or plan.asks)
        for s in plan.steps:
            self.assertEqual(
                (s.op, s.args["key"], s.args.get("merc")),
                ("item_edit", self.insight, True),
            )
        # an item the mercenary does not have is not made new
        edit = {"do": "edit", "item": "shield", "ethereal": True}
        self.assertEqual(self.read("make the merc's shield ethereal", edit).steps, [])

    def test_a_mercenary_in_another_clause(self):
        request = "delete my weapon and revive my merc"
        others = self.deletes(request, "right hand", remove("weapon"), REVIVE)
        self.assertEqual(others, ["set_mercenary"])
        level = {"do": "merc", "level": self.merc["max_level"]}
        request = f"delete my boots and make my merc level {level['level']}"
        others = self.deletes(request, "feet", remove("boots"), level)
        self.assertEqual(others, ["set_mercenary"])

    def test_put_and_throw_words(self):
        for request in (
            "throw away the weapon on my merc",
            "delete my mercs weapon and equip my shako",
        ):
            self.asks_only(request, remove("weapon"))
        shako = {"do": "equip", "item": "shako"}
        request = "equip my shako and delete the weapon on my merc"
        self.asks_only(request, shako, remove("weapon"))
        move = {"do": "move", "item": "weapon", "where": "stash"}
        self.asks_only("put the weapon on my merc in my stash", move)

    def test_the_item_named_twice(self):
        for request in (
            "my weapon stays, delete my merc's weapon",
            "keep my weapon, delete my merc's weapon",
            "keep my weapon and delete my merc's weapon",
        ):
            self.asks_only(request, remove("weapon"))
        for request in (
            "my merc's weapon stays, delete my weapon",
            "delete my weapon but not my merc's weapon",
        ):
            self.deletes(request, "right hand", remove("weapon"))

    def test_his_weapon(self):
        for request in (
            "revive my paladin's merc and delete his weapon",
            f"{WHO}: revive my merc and delete his weapon",
        ):
            self.asks_only(request, REVIVE, remove("weapon"))
            self.asks_only(request, REVIVE, remove("his weapon"))
        request = "revive my merc, level my paladin to 80 and delete his weapon"
        level = {"do": "level", "level": 80}
        self.deletes(request, "right hand", REVIVE, level, remove("weapon"))

    def test_a_clicked_choice_changes_the_mercenarys_item(self):
        keys = {i["where"]: i["key"] for i in self.merc["items"]}
        for request, more in (
            (
                "set enhanced damage on my merc's weapon to 1",
                {"set": [{"stat": "enhanced damage", "value": 1}]},
            ),
            ("make my merc's helm 6 sockets", {"sockets": 6}),
            (
                "upgrade my merc's weapon and make it ethereal",
                {"ethereal": True},
            ),
        ):
            with self.subTest(request):
                helm = "helm" in request
                item, name = (
                    ("helm", "Bitter Casque") if helm else ("weapon", "Insight")
                )
                key = keys["equipped head"] if helm else self.insight
                plan = self.read(request, {"do": "edit", "item": item, **more})
                self.assertEqual(plan.steps, [])
                self.assertEqual(len(plan.asks[0].picks), 1, plan.asks[0].question)
                cmds = plan.asks[0].picks[0]["commands"]
                self.assertEqual(cmds[0]["item"], f"merc {name}")
                plan = rehearse.rehearse(self.rv, cmds, WHO)
                self.assertEqual(
                    [(s.op, s.args["key"], s.args.get("merc")) for s in plan.steps],
                    [("item_edit", key, True)],
                    [a.question for a in plan.asks],
                )

    def test_no_mercenary_or_a_dead_one(self):
        manager = type(self.box.mgr)  # a request is tried on a copy of the manager
        run = manager.run
        for merc in (None, {"present": False}, dict(self.merc, dead=True)):

            def show(mgr, op, *args, merc=merc):
                out = run(mgr, op, *args)
                return dict(out, mercenary=merc) if op == "show" else out

            with mock.patch.object(manager, "run", show):
                self.asks("delete my merc's weapon", "weapon", "has no item matching")


if __name__ == "__main__":
    unittest.main()
