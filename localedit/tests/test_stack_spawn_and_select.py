"""A new rune, gem, shard or key (Misc.txt spawnstack 1) is made as 1, not a stack of 50; quivers, tomes and
throwing weapons are still made full; an asked stack size is made and named. "Low rolls" never change the
skill or class a roll picks (Hellfire Torch, Spiritkeeper)."""

from __future__ import annotations

import random
import unittest

from localedit import charview
from localedit.resolve import Resolver
from pd2save import armory
from pd2save.items import build_item

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "Phasinghydravid"
ONE = ("r30", "wss", "lbox", "pk1", "gpv", "t11")  # spawnstack 1, maxstack 50
FULL = {"aqv": 350, "cqv": 250, "tbk": 80, "jav": 100, "key": 50}  # spawnstack > 1


@unittest.skipIf(NO_DATA, NO_DATA)
class Built(unittest.TestCase):
    def test_spawnstack_one_is_made_as_one(self):
        for code in ONE:
            self.assertEqual(TABLES.item(code).spawnstack, 1, code)
            self.assertEqual(build_item(TABLES, code).quantity, 1, code)
            self.assertEqual(build_item(TABLES, code, quantity=7).quantity, 7, code)

    def test_quivers_tomes_and_throwing_weapons_are_made_full(self):
        for code, full in FULL.items():
            self.assertGreater(TABLES.item(code).spawnstack, 1, code)
            self.assertEqual(build_item(TABLES, code).quantity, full, code)

    def test_armory_simple_rune_and_shard_are_one(self):
        ctx = armory.Ctx(TABLES, random.Random(1), None)
        for code in ("r30", "wss"):
            it = armory.build(ctx, {"base_code": code, "is_simple": True}, "inventory")
            self.assertEqual(it.quantity, 1, code)


@unittest.skipIf(NO_DATA, NO_DATA)
class Made(Sandbox):
    def quantities(self, code: str, owner: str = WHO) -> list:
        items = self.mgr.run("items", {"owner": owner})["items"]
        return [i.get("quantity") for i in items if i["code"].strip() == code]

    def test_item_add_and_chat_give_make_one(self):
        for code in ONE:
            before = len(self.quantities(code))
            self.mgr.run("item_add", {"owner": WHO, "code": code, "where": "inventory"})
            self.assertEqual(self.quantities(code)[before:], [1], code)
        self.mgr.run("item_add", {"owner": WHO, "code": "aqv", "where": "inventory"})
        self.assertIn(350, self.quantities("aqv"))
        res = Resolver(self.mgr).resolve(
            [{"do": "give", "item": "ber rune", "count": 2}], WHO
        )
        self.assertEqual([a.question for a in res.asks], [])
        before = len(self.quantities("r30"))
        for s in res.steps:
            self.mgr.run(s.op, s.args)
        self.assertEqual(self.quantities("r30")[before:], [1, 1])
        self.char(WHO)

    def test_explicit_quantity_is_checked_described_and_made(self):
        args = {"owner": WHO, "code": "r30", "where": "inventory", "quantity": 7}
        self.assertEqual(
            charview.check([{"op": "item_add", "args": args}]), [("item_add", args)]
        )
        bad = dict(args, quantity=0)
        self.assertEqual(
            charview.check([{"op": "item_add", "args": bad}]),
            "item_add: a quantity of 1 or more",
        )
        line = charview.describe(self.mgr, "item_add", args)
        self.assertEqual(line, f"Add 1 x Ber Rune (stack of 7) to {WHO}'s inventory")
        self.assertIn(
            "(stacks of 7)",
            charview.describe(self.mgr, "item_add", dict(args, count=2)),
        )
        plain = {k: v for k, v in args.items() if k != "quantity"}
        self.assertEqual(
            charview.describe(self.mgr, "item_add", plain),
            f"Add 1 x Ber Rune to {WHO}'s inventory",
        )
        added = self.mgr.run("item_add", args)["added"]
        items = self.mgr.run("items", {"owner": WHO})["items"]
        self.assertEqual([i["quantity"] for i in items if i["key"] in added], [7])

    def test_make_then_stash_put_adds_one_to_the_counter(self):
        from localedit import app as appmod

        app = appmod.App(
            port=0,
            save_dir=str(self.save),
            data_dir=str(self.tmp / "editor"),
            model_url="http://127.0.0.1:9",
        )
        app.mgr, app.problem = self.mgr, ""
        app.warm()
        try:
            n = app.find_items("ber rune")["items"][0]["n"]
            made = app.make(WHO, n, "inventory", [])["steps"]
        finally:
            app.trial.close()
        args = {"owner": WHO, "code": "r30", "where": "inventory"}
        self.assertEqual(made, [{"op": "item_add", "args": args}])
        key = self.mgr.run("item_add", args)["added"][0]
        old = self.mgr.load_stash(False)[1].currency().get("r30", 0)
        self.mgr.run("stash_put", {"owner": WHO, "key": key})
        self.assertEqual(
            self.mgr.load_stash(False)[1].currency().get("r30", 0), old + 1
        )


@unittest.skipIf(NO_DATA, NO_DATA)
class LowRolls(Sandbox):
    """Hellfire Torch's class roll (func 36) and Spiritkeeper's random-skill roll (func 12) have no lowest end:
    a low-roll request lowers the other rolls and leaves the class or skill picked."""

    def forged(self, spec: dict) -> dict:
        return {
            r["key"]: r for r in self.mgr.run("forge_preview", {"spec": spec})["rolls"]
        }

    def torch(self) -> dict:
        items = self.mgr.run("items", {"owner": WHO})["items"]
        key = next(i["key"] for i in items if "Hellfire Torch" in i["name"])
        pv = self.mgr.run(
            "item_edit_preview", {"owner": WHO, "key": key, "merc": False}
        )
        return {r["key"]: r for r in pv["rolls"]}

    def test_new_items_keep_the_class_and_skill(self):
        rv = Resolver(self.mgr)
        for item, choice in (("hellfire torch", "u1"), ("spiritkeeper", "u7")):
            perfect = (
                rv.resolve([{"do": "give", "item": item}], WHO).steps[0].args["spec"]
            )
            res = rv.resolve([{"do": "give", "item": item, "rolls": "low"}], WHO)
            self.assertEqual([a.question for a in res.asks], [])
            spec = res.steps[0].args["spec"]
            self.assertNotIn(choice, spec["rolls"], item)
            self.assertEqual(spec.get("class"), perfect.get("class"), item)
            pv, was = self.forged(spec), self.forged(perfect)
            self.assertEqual(pv[choice]["value"], was[choice]["value"], item)
            for k, v in spec["rolls"].items():
                self.assertEqual(v, min(pv[k]["min"], pv[k]["max"]), (item, k))

    def test_owned_torch_keeps_its_class(self):
        before = self.torch()
        self.assertTrue(before["u1"].get("choice"))
        res = Resolver(self.mgr).resolve(
            [{"do": "edit", "item": "hellfire torch", "rolls": "low"}], WHO
        )
        self.assertEqual([a.question for a in res.asks], [])
        self.assertNotIn("u1", res.steps[0].args["changes"]["rolls"])
        for s in res.steps:
            self.mgr.run(s.op, s.args)
        after = self.torch()
        self.assertEqual(after["u1"]["value"], before["u1"]["value"])
        for k in ("u2", "u3", "u4", "u5"):
            self.assertEqual(after[k]["value"], after[k]["min"], k)
        self.char(WHO)
