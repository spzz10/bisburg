"""A chat move of an item named with the place it lies in ("move the shako in my stash to my inventory") moves the
copy lying there, not the worn one, whatever command the model wrote for it. Nothing is deleted or made."""

from __future__ import annotations

import random
import unittest

from localedit import engine, ground, places
from localedit.resolve import Resolver
from pd2save.items import FLAG_ETHEREAL

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox, assert_clean
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO, SHARED = "Ninety", "shared"
NAMES = "needs a whole table set (string.tbl)"
SHAKO = "uap"
TO_INVENTORY = (
    "move the shako in my stash to my inventory",
    "move the shako from my stash to my inventory",
    "put the shako in my stash into inventory",
    "put the shako in my stash in my inventory",
    "throw my shako from my stash into my inventory",
    "move the shako in their stash to my inventory",
    "move the harlequin crest in my stash to my inventory",
)
TO_SHARED = (
    "move the shako from my stash to the shared stash",
    "put the shako in my stash in the shared stash",
)
FROM_SHARED = (
    "move the shako from the shared stash to my inventory",
    "put the shako in the shared stash into inventory",
)


def models(request: str, where: str) -> tuple[dict, ...]:
    """What the model may write for a move: the move, a new item, a delete, or a question."""
    item = "harlequin crest" if "crest" in request else "shako"
    return (
        {"do": "move", "item": item, "where": where},
        {"do": "give", "item": item, "where": where},
        {"do": "remove", "item": item},
        {"do": "ask", "question": "Which one?"},
    )


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class MoveNamedPlace(Sandbox):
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
        """{place: (key, defense) of the shako there}. The worn one has 141 defense, the others 98."""
        out = {}
        for owner in (WHO, SHARED):
            for i in self.mgr.run("items", {"owner": owner})["items"]:
                if i["code"].strip() != SHAKO:
                    continue
                place = SHARED if owner == SHARED else i["where"].split()[0]
                self.assertNotIn(place, out)
                pv = self.mgr.run(
                    "item_edit_preview", {"owner": owner, "key": i["key"]}
                )
                (row,) = [r for r in pv["rolls"] if r["key"] == "def"]
                out[place] = i["key"], row["value"]
        return out

    def moved(self, request: str, src: str, dest: str) -> None:
        """All four model commands plan the one move of the shako in `src` to `dest`; written, only that one
        moves."""
        old = self.shakos()
        for cmd in models(request, "shared stash" if dest == SHARED else dest):
            with self.subTest(request, do=cmd["do"]):
                plan = self.read(request, cmd)
                self.assertEqual([a.question for a in plan.asks], [])
                self.assertEqual([s.op for s in plan.steps], ["item_move"])
                args = plan.steps[0].args
                self.assertEqual(args["key"], old[src][0])
                self.assertEqual(args["owner"], SHARED if src == SHARED else WHO)
                self.assertEqual(
                    args.get("to_owner", args["owner"]),
                    SHARED if dest == SHARED else WHO,
                )
                self.assertEqual(args["where"].split(":")[0], dest)
                files = {f: f.read_bytes() for f in self.save.iterdir() if f.is_file()}
                self.write(plan)
                new = {p: d for p, (_, d) in self.shakos().items()}
                want = {p: d for p, (_, d) in old.items() if p != src}
                self.assertEqual(new, {**want, dest: old[src][1]})
                for f, data in files.items():
                    f.write_bytes(data)

    # ------------------------------------------------------------ the copy in the place named
    def test_stash_to_inventory(self):
        for request in TO_INVENTORY:
            self.moved(request, "stash", "inventory")

    def test_stash_to_shared_stash(self):
        for request in TO_SHARED:
            self.moved(request, "stash", SHARED)

    def test_out_of_the_shared_stash(self):
        self.give("shared stash")
        for request in FROM_SHARED:
            self.moved(request, SHARED, "inventory")

    def test_cube(self):
        self.give("cube")
        self.moved("move the shako in the cube to my inventory", "cube", "inventory")

    def test_a_misspelt_name(self):
        cmd = {"do": "move", "item": "shako", "where": "inventory"}
        (step,) = self.read("move the shacko in my stash to my inventory", cmd).steps
        self.assertEqual(step.args["key"], self.shakos()["stash"][0])

    def test_the_word_of_a_slot(self):
        """ "helm" is the one worn, unless the request says where it lies and a copy of that name is there."""
        cmd = {"do": "give", "item": "great helm", "where": "stash"}
        self.write(self.read("give me a great helm in my stash", cmd))
        cmd = {"do": "move", "item": "helm", "where": "inventory"}
        (step,) = self.read("move the helm in my stash to my inventory", cmd).steps
        self.assertIn(f"from {WHO}'s stash to", step.line)

    def test_rolls_corruption_and_ethereal_stay(self):
        cmd = {"do": "edit", "item": "shako", "ethereal": True}
        self.write(self.read("make the shako in my stash ethereal", cmd))
        cmd = {"do": "corrupt", "item": "shako", "outcome": "2 sockets"}
        self.write(self.read("corrupt the shako in my stash with 2 sockets", cmd))

        def at(page: int):
            items = assert_clean(self, self.save / f"{WHO}.d2s").items.items
            (it,) = [
                i
                for i in items
                if i.code.strip() == SHAKO and (i.mode, i.page) == (0, page)
            ]
            return it

        def facts(it) -> tuple:
            return it.flag(FLAG_ETHEREAL), it.sockets, it.defense, it.stats

        old = facts(at(6))
        self.assertEqual(old[:2], (True, 2))
        self.moved(TO_INVENTORY[0], "stash", "inventory")
        self.write(self.read(TO_INVENTORY[0], models("", "inventory")[2]))
        self.assertEqual(facts(at(1)), old)

    # ------------------------------------------------------------ as before
    def test_the_destination_is_not_the_source(self):
        self.moved("put my shako in the shared stash", "equipped", SHARED)
        self.mgr.run("item_remove", {"owner": WHO, "key": self.shakos()["stash"][0]})
        for request in (
            "put my shako in my stash",
            "move my shako to my stash",
            "stash my shako",
        ):
            self.moved(request, "equipped", "stash")

    def test_the_worn_one_with_another_in_the_stash(self):
        key = self.shakos()["equipped"][0]
        for request in (
            "put my shako in my stash",
            "move my shako to my stash",
            "stash my shako",
        ):
            for cmd in models(request, "stash"):
                with self.subTest(request, do=cmd["do"]):
                    (step,) = self.read(request, cmd).steps
                    self.assertEqual((step.op, step.args["key"]), ("item_move", key))

    def test_none_in_the_place(self):
        self.moved(
            "move the shako from my cube to my inventory", "equipped", "inventory"
        )

    def test_delete(self):
        key = self.shakos()["stash"][0]
        for verb in ("remove", "delete"):
            request = f"{verb} the shako in my stash"
            (step,) = self.read(request, {"do": "remove", "item": "shako"}).steps
            self.assertEqual((step.op, step.args["key"]), ("item_remove", key))


class MoveRequest(unittest.TestCase):
    """The text alone."""

    def test_the_item_without_its_place(self):
        for request in TO_INVENTORY + TO_SHARED + FROM_SHARED:
            with self.subTest(request):
                item = "harlequin crest" if "crest" in request else "shako"
                where = "shared stash" if request in TO_SHARED else "inventory"
                self.assertEqual(ground.move_request(request), (item, where))

    def test_not_an_owned_item(self):
        for request in (
            "put the copy in the cube",
            "put a shako in my stash",
            "put a shako from my stash in my inventory",
            "put the ber in the shako in my stash",
            "put the ber in the shako in my stash in my inventory",
        ):
            with self.subTest(request):
                self.assertIsNone(ground.move_request(request))

    def test_sources(self):
        for request, want in (
            (TO_INVENTORY[0], [("shako", "stash")]),
            ("put my shako in my stash", [("shako", None)]),
            (
                "move the shako in my stash to my inventory and put my torch in the cube",
                [("shako", "stash"), ("torch", None)],
            ),
            (
                "move my torch and anni from my stash to my inventory please",
                [("torch and anni", "stash")],
            ),
        ):
            with self.subTest(request):
                got = [(m.item, m.source) for m in places.read_moves(request)]
                self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
