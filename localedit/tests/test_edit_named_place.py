"""A chat edit or corruption of an item named with its place ("make the shako in my stash ethereal") is about the
copy lying there, not the worn one. A place that belongs to another item, or holds no such copy, changes nothing."""

from __future__ import annotations

import random
import unittest

from localedit import engine, rehearse
from localedit.resolve import Resolver
from pd2save.items import FLAG_ETHEREAL

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox, assert_clean
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO = "Ninety"
NAMES = "needs a whole table set (string.tbl)"
SHAKO, BER = "uap", "r30"
# where an item lies, as the file says it: (mode, page)
AT = {(1, 0): "equipped", (0, 1): "inventory", (0, 4): "cube", (0, 6): "stash"}


def edit(**more) -> dict:
    return {"do": "edit", "item": "shako", **more}


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class EditNamedPlace(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.mgr.run("set_stats", {"name": WHO, "strength": 200})
        self.write(
            self.read(
                "equip a perfect shako",
                {"do": "equip", "item": "shako", "rolls": "perfect"},
            )
        )
        self.give("stash")

    def give(self, where: str) -> None:
        cmd = {"do": "give", "item": "shako", "rolls": "low", "where": where}
        self.write(self.read(f"give me a low roll shako in my {where}", cmd))

    def read(self, request: str, *cmds: dict):
        rv = Resolver(self.mgr)
        return engine._read(
            rv, request, WHO, True, rv.characters(), [dict(c) for c in cmds], {}
        ).result

    def write(self, plan) -> None:
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertTrue(plan.steps)
        for s in plan.steps:
            random.seed(s.seed)
            try:
                self.mgr.run(s.op, s.args)
            finally:
                random.seed()

    def shakos(self) -> dict:
        """{place: the shako there}, read from the written file."""
        items = assert_clean(self, self.save / f"{WHO}.d2s").items.items
        got = [i for i in items if i.code.strip() == SHAKO]
        out = {AT[i.mode, i.page if i.mode == 0 else 0]: i for i in got}
        self.assertEqual(len(out), len(got))
        return out

    def key(self, place: str) -> str:
        (key,) = [
            i["key"]
            for i in self.mgr.run("items", {"owner": WHO})["items"]
            if i["code"].strip() == SHAKO and i["where"].split()[0] == place
        ]
        return key

    def changed(self, place: str, request: str, cmd: dict, plan=None):
        """The request plans one step, on the copy in `place`, and writing it changes only that copy: that copy."""
        plan = plan or self.read(request, cmd)
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.args["key"] for s in plan.steps], [self.key(place)])
        self.assertIn(f"({WHO}, {place}", plan.steps[0].line)
        old = {p: i.to_bytes() for p, i in self.shakos().items()}
        self.write(plan)
        new = self.shakos()
        self.assertEqual(
            [p for p in old if new[p].to_bytes() != old[p]], [place], request
        )
        self.assertEqual(new.keys(), old.keys())
        return new[place]

    # ------------------------------------------------------------ the copy in the place named
    def test_ethereal(self):
        for request in (
            "make the shako in my stash ethereal",
            "make the harlequin crest in my stash ethereal",
            "take the shako from my stash and make it ethereal",
        ):
            with self.subTest(request):
                file = self.save / f"{WHO}.d2s"
                keep = file.read_bytes()
                item = "harlequin crest" if "crest" in request else "shako"
                cmd = dict(edit(ethereal=True), item=item)
                it = self.changed("stash", request, cmd)
                self.assertTrue(it.flag(FLAG_ETHEREAL))
                file.write_bytes(keep)

    def test_perfect(self):
        self.assertEqual(self.shakos()["stash"].defense, 98)
        request = "make the shako in my stash perfect"
        it = self.changed("stash", request, edit(rolls="perfect"))
        self.assertEqual(it.defense, 141)

    def test_reroll(self):
        self.changed("stash", "reroll the shako in my stash", edit(rolls="random"))

    def test_set_a_stat(self):
        cmd = edit(set=[{"stat": "mf", "value": 40}])
        request = "set mf to 40 on the shako in my stash"
        self.assertIn("25", self.read(request, cmd).steps[0].line)
        self.changed("stash", request, cmd)
        (row,) = [
            r
            for r in self.mgr.run(
                "item_edit_preview", {"owner": WHO, "key": self.key("stash")}
            )["rolls"]
            if "Magic" in r["line"]
        ]
        self.assertEqual(row["value"], 40)

    def test_sockets_then_a_rune(self):
        request = "add 2 sockets to the shako in my stash"
        it = self.changed("stash", request, edit(sockets=2))
        self.assertEqual(it.sockets, 2)
        request = "put a ber in the shako in my stash"
        it = self.changed("stash", request, edit(fill=["ber"]))
        self.assertEqual([c.code.strip() for c in it.children], [BER])

    def test_corrupt_then_perfect(self):
        it = self.changed(
            "stash",
            "corrupt the shako in my stash with 2 sockets",
            {"do": "corrupt", "item": "shako", "outcome": "2 sockets"},
        )
        self.assertEqual(it.sockets, 2)
        request = "make the shako in my stash perfect"
        self.changed("stash", request, edit(rolls="perfect"))

    def test_the_question_about_an_upgrade(self):
        request = "upgrade the shako in my stash and make it perfect"
        plan = self.read(request, edit(rolls="perfect"))
        self.assertEqual(plan.steps, [])
        (ask,) = plan.asks
        self.assertNotIn("already as you asked", ask.question)
        self.assertEqual(len(ask.picks), 1, ask.question)
        cmds = ask.picks[0]["commands"]
        plan = rehearse.rehearse(Resolver(self.mgr), cmds, WHO)
        self.changed("stash", request, cmds[0], plan)

    def test_inventory(self):
        self.give("inventory")
        request = "make the shako in my inventory eth"
        self.changed("inventory", request, edit(ethereal=True))

    def test_the_word_of_a_slot(self):
        """ "helm" is the one worn, unless the request says where it lies and a copy of that name is there."""
        for where in ("stash", "inventory"):
            cmd = {"do": "give", "item": "great helm", "where": where}
            self.write(self.read(f"give me a great helm in my {where}", cmd))
            request = f"make the helm in my {where} ethereal"
            plan = self.read(request, dict(edit(ethereal=True), item="helm"))
            (step,) = plan.steps
            self.assertIn(f"({WHO}, {where}", step.line)

    # ------------------------------------------------------------ as before
    def test_no_place(self):
        self.changed("equipped", "make my shako ethereal", edit(ethereal=True))

    def test_the_place_of_the_rune(self):
        for request in (
            "put the ber from my stash in my shako",
            "fill my shako with a ber from my stash",
            "put in my shako the ber from my stash",
        ):
            with self.subTest(request):
                plan = self.read(request, edit(fill=["ber"]))
                self.assertEqual(plan.steps, [])
                self.assertIn("has no sockets", plan.asks[0].question)
        self.write(self.read("add a socket to my shako", edit(sockets=1)))
        self.changed("equipped", request, edit(fill=["ber"]))

    def edited(self, request: str, *cmds: dict) -> list[str]:
        """The keys of the plan's edit steps, for a request with other commands or several edits in it."""
        plan = self.read(request, *cmds)
        self.assertEqual([a.question for a in plan.asks], [])
        keys = [s.args["key"] for s in plan.steps if s.op == "item_edit"]
        self.assertTrue(keys)
        return keys

    def test_the_place_of_a_new_item(self):
        give = {"do": "give", "item": "shako", "where": "stash"}
        for request in (
            "give me a shako in my stash and make my shako ethereal",
            "make a shako in my stash and make my shako ethereal",
            "give me a low roll shako in my stash and make my worn shako ethereal",
        ):
            with self.subTest(request):
                got = self.edited(request, give, edit(ethereal=True))
                self.assertEqual(got, [self.key("equipped")])

    def test_a_new_item_and_the_one_in_the_place(self):
        give = {"do": "give", "item": "shako", "where": "inventory"}
        for request in (
            "give me a shako in my inventory and make the shako in my stash ethereal",
            "make the shako in my stash ethereal and give me a shako in my inventory",
        ):
            with self.subTest(request):
                got = self.edited(request, give, edit(ethereal=True))
                self.assertEqual(got, [self.key("stash")])

    def test_the_place_of_a_copy(self):
        old = self.key("stash")
        cmds = {"do": "copy", "item": "shako", "where": "stash"}, edit(ethereal=True)
        for request in (
            "make a copy of my shako in my stash and make it ethereal",
            "copy the shako in my stash and make it ethereal",
            "duplicate my shako in my stash and make my shako ethereal",
        ):
            with self.subTest(request):
                self.assertNotIn(old, self.edited(request, *cmds))

    def test_the_place_it_is_put_in(self):
        request = "put my shako in my stash and make it ethereal"
        got = self.edited(request, edit(ethereal=True))
        self.assertEqual(got, [self.key("equipped")])

    def test_also_named_without_the_place(self):
        """Which of the two an edit is about is not known: planned as when no place is said."""
        worn = self.key("equipped")
        self.mgr.run(
            "item_edit",
            {"owner": WHO, "key": worn, "changes": {"rolls": {"def": 100}}},
        )
        worn, old = self.key("equipped"), self.key("stash")
        eth, perfect = edit(ethereal=True), edit(rolls="perfect")
        for request in (
            "make the shako in my stash ethereal and my worn shako perfect",
            "make my worn shako perfect and the shako in my stash ethereal",
            "make the shako in my stash ethereal and make my harlequin crest perfect",
        ):
            with self.subTest(request):
                got = self.edited(request, eth, perfect)
                self.assertNotIn(old, got)
                self.assertIn(worn, got)

    def test_a_name_of_several_words_is_one_mention(self):
        for name in ("harlequin crest", "harlequin crest shako"):
            request = f"make the {name} in my stash ethereal"
            with self.subTest(request):
                for item in ("shako", "harlequin crest"):
                    got = self.read(request, dict(edit(ethereal=True), item=item))
                    if got.steps:  # else asked back: a name not in the request
                        self.assertEqual(got.steps[0].args["key"], self.key("stash"))
                self.assertTrue(got.steps)

    def test_no_copy_there(self):
        request = "make the shako in my cube ethereal"
        self.changed("equipped", request, edit(ethereal=True))


if __name__ == "__main__":
    unittest.main()
