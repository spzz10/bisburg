"""Gems, runes and jewels named on a new item in chat go in its sockets ("a shako with a perfect topaz in it"), as
the two-clause wording does: the give or equip, then an edit of that same item with `fill`. What does not fit is
asked back, and nothing is made with the fillers left off."""

from __future__ import annotations

import random
import unittest

from localedit import engine, ground, rehearse
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox, assert_clean
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO = "Ninety"
NAMES = "needs a whole table set (string.tbl)"
SHAKO, MASK, MONARCH, CROWN = "uap", "msk", "uit", "urn"
TOPAZ, DIAMOND, BER, UM = "gpy", "gpw", "r30", "r22"


def give(item: str, **more) -> dict:
    return {"do": "give", "item": item, **more}


def equip(item: str, **more) -> dict:
    return {"do": "equip", "item": item, **more}


def fill(item: str, *names: str) -> dict:
    return {"do": "edit", "item": item, "fill": list(names)}


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class NewItemFillers(Sandbox):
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

    def write(self, plan) -> list:
        """The plan written as "Do it" writes it; the character's items afterwards."""
        self.assertEqual([a.question for a in plan.asks], [])
        for s in plan.steps:
            random.seed(s.seed)
            try:
                self.mgr.run(s.op, s.args)
            finally:
                random.seed()
        return self.items()

    def items(self) -> list:
        return assert_clean(self, self.save / f"{WHO}.d2s").items.items

    def coded(self, items: list, code: str) -> list:
        return [i for i in items if i.code.strip() == code]

    def check(self, items: list, code: str, sockets: int, *inside: str):
        """The one item of `code` with these sockets and fillers in order, and no loose copy of a filler."""
        got = self.coded(items, code)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].sockets, sockets)
        self.assertEqual([c.code.strip() for c in got[0].children], list(inside))
        for c in set(inside):
            self.assertEqual(self.coded(items, c), [], "a loose copy was added")
        return got[0]

    def asks(self, request: str, *cmds: dict) -> str:
        """The question of a request that plans nothing."""
        plan = self.read(request, *cmds)
        self.assertEqual([s.line for s in plan.steps], [])
        self.assertEqual(len(plan.asks), 1, [a.question for a in plan.asks])
        return plan.asks[0].question

    # ------------------------------------------------------------ fillers named with the item
    def test_shako_with_a_gem(self):
        for request in (
            "give me a shako with a perfect topaz in it",
            "give me a shako socketed with a perfect topaz",
            "give me a shako with 1 socket filled with a perfect topaz",
        ):
            for more in ({}, {"sockets": 1}):
                with self.subTest(request, **more):
                    plan = self.read(request, give("shako", **more))
                    self.assertEqual(
                        [s.op for s in plan.steps], ["forge_item", "item_edit"]
                    )
                    it = self.check(self.write(plan), SHAKO, 1, TOPAZ)
                    key = next(
                        i["key"]
                        for i in self.mgr.run("items", {"owner": WHO})["items"]
                        if i["code"].strip() == SHAKO
                    )
                    self.assertEqual(it.quality, 7)
                    self.mgr.run("item_remove", {"owner": WHO, "key": key})

    def test_equip(self):
        plan = self.read(
            "equip a shako with 1 socket and an um rune in it",
            equip("shako", sockets=1),
        )
        self.assertEqual(plan.steps[-2].op, "equip_item")
        it = self.check(self.write(plan), SHAKO, 1, UM)
        self.assertEqual(it.mode, 1)

    def test_equip_with_two_fillers(self):
        """The 2 counts the fillers, not the item: one is put on, with both in it."""
        sword, two = "7gd", "with 2 perfect topazes in it"
        for request, cmd, code, inside in (
            (f"equip a shako {two}", equip("shako"), SHAKO, TOPAZ),
            (f"equip a shako {two}", equip("harlequin crest"), SHAKO, TOPAZ),
            (
                "equip a crown of ages with 2 ber runes",
                equip("crown of ages"),
                CROWN,
                BER,
            ),
            (
                "equip a 2 socketed crown of ages with two bers",
                equip("crown of ages", sockets=2),
                CROWN,
                BER,
            ),
            (
                "equip a grandfather with 2 bers in it",
                equip("grandfather"),
                sword,
                BER,
            ),
            (
                "equip a 2 socket monarch with 2 perfect diamonds",
                equip("monarch", sockets=2),
                MONARCH,
                DIAMOND,
            ),
        ):
            with self.subTest(request, item=cmd["item"]):
                file = self.save / f"{WHO}.d2s"
                keep = file.read_bytes()
                plan = self.read(request, cmd)
                ops = [s.op for s in plan.steps if s.op != "set_stats"]
                self.assertEqual(ops, ["equip_item", "item_edit"])
                it = self.check(self.write(plan), code, 2, inside, inside)
                self.assertEqual(it.mode, 1)
                file.write_bytes(keep)

    def test_equip_and_put_two_in_it(self):
        plan = self.read(
            "equip a shako and put 2 perfect topazes in it",
            equip("shako"),
            fill("shako", "perfect topaz", "perfect topaz"),
        )
        self.check(self.write(plan), SHAKO, 2, TOPAZ, TOPAZ)

    def test_equip_two_of_an_item(self):
        for request, item in (
            ("equip 2 sojs", "soj"),
            ("equip two sojs", "soj"),
            ("equip both sojs", "stone of jordan"),
            ("equip Ninety with 2 sojs", "stone of jordan"),
            ("equip Ninety with 2 stones of jordan", "stone of jordan"),
        ):
            with self.subTest(request):
                plan = self.read(request, equip(item))
                self.assertEqual([a.question for a in plan.asks], [])
                ops = [s.op for s in plan.steps if s.op != "set_stats"]
                self.assertEqual(ops, ["equip_item", "equip_item"])

    def test_two_weapons_are_still_two(self):
        for request in (
            "dual wield grandfathers",
            "equip dual grandfathers",
            "equip Ninety with two eth grandfathers",
        ):
            with self.subTest(request):
                rv = Resolver(self.mgr)
                got, _ = ground.ground(
                    request, [equip("grandfather")], rv.characters(), rv.cat
                )
                self.assertEqual([c["do"] for c in got], ["equip", "equip"])

    def test_equip_on_the_mercenary(self):
        act2 = next(
            x["id"]
            for x in self.mgr.run("show", {"name": WHO, "section": "mercenary"})[
                "mercenary"
            ]["types"]
            if x["act"] == 2
        )
        self.mgr.run("set_mercenary", {"name": WHO, "type": act2, "level": 90})
        plan = self.read(
            "equip my merc with a shako with an um rune in it",
            equip("shako", merc=True),
        )
        self.write(plan)
        ch = assert_clean(self, self.save / f"{WHO}.d2s")
        self.check(ch.merc_items.items, SHAKO, 1, UM)

    def test_plain_base(self):
        request = "give me a 3 socket mask with 3 perfect topazes"
        for cmds in (
            [give("mask", sockets=3)],
            [give("mask", sockets=3), give("perfect topaz", count=3)],
            [give("mask"), give("perfect topazes", count=3)],
            [give("mask", sockets=3), fill("mask", *["perfect topaz"] * 3)],
        ):
            with self.subTest(cmds):
                plan = self.read(request, *cmds)
                self.assertEqual([s.op for s in plan.steps], ["item_add", "item_edit"])
        self.check(self.write(plan), MASK, 3, TOPAZ, TOPAZ, TOPAZ)

    def test_as_many_sockets_as_fillers(self):
        plan = self.read(
            "give me a crown of ages with 2 ber runes", give("crown of ages")
        )
        self.check(self.write(plan), CROWN, 2, BER, BER)

    def test_rolls_and_fillers(self):
        for cmds in (
            [give("crown of ages")],
            [give("crown of ages"), give("ber rune", count=2)],
        ):
            plan = self.read(
                "give me a crown of ages with 25 all res and 2 ber runes", *cmds
            )
            self.assertEqual(len(plan.steps), 2)
            self.assertIn("All Resistances +25", plan.steps[0].line)
        self.check(self.write(plan), CROWN, 2, BER, BER)

    def test_every_socket(self):
        for request, more in (
            ("give me a 4 socket monarch filled with perfect diamonds", {"sockets": 4}),
            ("give me a 4 socket monarch with perfect diamonds", {"sockets": 4}),
            ("give me a monarch filled with perfect diamonds", {}),
        ):
            with self.subTest(request):
                plan = self.read(request, give("monarch", **more))
                self.assertEqual(len(plan.steps), 2, [a.question for a in plan.asks])
                self.assertEqual(
                    plan.steps[1].args["changes"]["fillers"], [DIAMOND] * 4
                )
        self.check(self.write(plan), MONARCH, 4, *[DIAMOND] * 4)

    def test_order_and_empty_sockets(self):
        plan = self.read(
            "give me a monarch with 4 sockets, a ber and 2 perfect diamonds in it",
            give("monarch", sockets=4),
        )
        self.check(self.write(plan), MONARCH, 4, BER, DIAMOND, DIAMOND)

    def test_a_run_of_runes(self):
        plan = self.read(
            "give me a 4 socket monarch with tal thul ort amn",
            give("monarch", sockets=4),
        )
        self.assertIn("-> Spirit", plan.steps[-1].line)
        self.check(self.write(plan), MONARCH, 4, "r07", "r10", "r09", "r11")

    def test_the_same_rune_said_again(self):
        plan = self.read(
            "give me a 4 socket monarch with ber ber ber ber",
            give("monarch", sockets=4),
        )
        self.check(self.write(plan), MONARCH, 4, *[BER] * 4)

    def test_what_follows_the_fillers_is_no_stat(self):
        plan = self.read(
            "give me a shako with an um rune in it, level 95",
            give("shako"),
            {"do": "level", "level": 95},
        )
        self.check(self.write(plan), SHAKO, 1, UM)

    def test_in_the_shared_stash(self):
        plan = self.read(
            "give me a shako with an um rune in it in my shared stash",
            give("shako", where="shared stash"),
        )
        self.write(plan)
        self.assertIn("shared stash (tab 1)", plan.steps[1].line)
        stash = assert_clean(self, self.save / "pd2_shared.stash")
        got = [i for i in self.coded(stash.items.items, SHAKO) if i.children]
        self.assertEqual([c.code.strip() for c in got[0].children], [UM])

    def test_two_clauses_on_a_plain_base(self):
        plan = self.read(
            "give me a mask with 3 sockets and put 3 perfect topazes in it",
            give("mask", sockets=3),
            fill("mask", *["perfect topaz"] * 3),
        )
        self.check(self.write(plan), MASK, 3, TOPAZ, TOPAZ, TOPAZ)

    def test_two_clauses(self):
        """The wording that already worked in the plan is also written, with the sockets it needs."""
        for more in ({}, {"sockets": 1}):
            plan = self.read(
                "give me a shako and put a perfect topaz in it",
                give("shako", **more),
                fill("shako", "perfect topaz"),
            )
            self.assertEqual(len(plan.steps), 2, [a.question for a in plan.asks])
        self.check(self.write(plan), SHAKO, 1, TOPAZ)

    def test_a_filler_also_asked_for_loose(self):
        plan = self.read(
            "give me a shako with a perfect topaz in it and a perfect topaz",
            give("shako"),
            give("perfect topaz"),
        )
        self.assertEqual(
            sorted(s.op for s in plan.steps), ["forge_item", "item_add", "item_edit"]
        )

    # ------------------------------------------------------------ asked back, nothing made
    def test_too_many(self):
        for request, cmd, want in (
            ("a shako with 1 socket and 2 bers in it", give("shako", sockets=1), "1"),
            ("a mask with 5 perfect topazes", give("mask"), "3"),
            ("a mask with 9 perfect topazes in it", give("mask"), "3"),
            ("a soj with a ber in it", give("soj"), "cannot have sockets"),
        ):
            with self.subTest(request):
                self.assertIn(want, self.asks(f"give me {request}", cmd))

    def test_more_than_one_new_item(self):
        for request in (
            "give me 2 shakos with a perfect topaz in each",
            "give me 2 shakos with a perfect topaz",
        ):
            with self.subTest(request):
                q = self.asks(request, give("shako", count=2))
                self.assertIn("one new item at a time", q)
        q = self.asks("equip 2 shakos with a perfect topaz in each", equip("shako"))
        self.assertIn("one new item at a time", q)

    def test_how_many(self):
        q = self.asks("give me a mask with perfect topazes", give("mask"))
        self.assertIn("How many", q)

    def test_a_roll_out_of_range_keeps_the_fillers_on_the_click(self):
        plan = self.read(
            "give me a crown of ages with 40 all res and 2 ber runes",
            give("crown of ages"),
        )
        self.assertEqual(plan.steps, [])
        plan = rehearse.rehearse(
            Resolver(self.mgr), plan.asks[0].picks[0]["commands"], WHO
        )
        self.check(self.write(plan), CROWN, 2, BER, BER)

    def test_a_facet_choice_keeps_the_new_item(self):
        plan = self.read(
            "give me a shako with 141 defense and a rainbow facet in it", give("shako")
        )
        self.assertEqual(plan.steps, [])
        self.assertTrue(plan.asks[0].picks)
        plan = rehearse.rehearse(
            Resolver(self.mgr), plan.asks[0].picks[0]["commands"], WHO
        )
        self.check(self.write(plan), SHAKO, 1, "jew")

    # ------------------------------------------------------------ guards
    def test_the_old_one_is_not_changed(self):
        self.mgr.run(
            "forge_item",
            {
                "owner": WHO,
                "spec": {"quality": "unique", "id": 248, "sockets": 1},
                "where": "stash",
            },
        )
        old = self.coded(self.items(), SHAKO)[0].to_bytes()
        for cmd in (give("shako"), equip("shako")):
            plan = self.read(f"{cmd['do']} a shako with a perfect topaz in it", cmd)
            self.assertEqual([a.question for a in plan.asks], [])
        items = self.coded(self.write(plan), SHAKO)
        self.assertEqual(len(items), 2)
        self.assertIn(old, [i.to_bytes() for i in items])
        self.assertEqual(sorted(len(i.children) for i in items), [0, 1])

    def test_two_items_stay_two(self):
        plan = self.read(
            "give me a shako and a perfect topaz", give("shako"), give("perfect topaz")
        )
        self.assertEqual([s.op for s in plan.steps], ["forge_item", "item_add"])

    def test_rolls_are_still_rolls(self):
        plan = self.read("give me a torch with 20 all res", give("torch"))
        self.assertEqual(len(plan.steps), 1)
        self.assertEqual(list(plan.steps[0].args["spec"]["rolls"].values()), [20])

    def test_a_runeword_in_it(self):
        plan = self.read(
            "give me a monarch with 4 sockets and a spirit in it",
            give("monarch", sockets=4),
            give("spirit"),
        )
        spec = plan.steps[0].args["spec"]
        self.assertEqual((spec["quality"], spec["base"]), ("runeword", MONARCH))

    def test_an_item_the_character_has(self):
        self.mgr.run(
            "forge_item",
            {
                "owner": WHO,
                "spec": {"quality": "unique", "id": 248, "sockets": 1},
                "where": "stash",
            },
        )
        plan = self.read("put a ber in my shako", fill("shako", "ber"))
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.check(self.write(plan), SHAKO, 1, BER)


if __name__ == "__main__":
    unittest.main()
