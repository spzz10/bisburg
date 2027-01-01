"""A chat request that puts an item the character has into the shared stash moves the worn copy there: the shared
stash is then where the item goes, not where it is. Named as where the item is, it is the source as before."""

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
NONE_THERE = 'The shared stash has no item matching "shako".'
DELETES = (
    "drop the shako in the shared stash",
    "toss the shako in the shared stash",
    "throw the shako in the shared stash",
    "dump the shako in the shared stash",
    "throw the shako in the shared stash away",
)
LIE = {"equipped": 141, "stash": 98}  # {place: defense} before a request
VERBS = (
    "put place store drop throw move keep stash send stick toss dump transfer".split()
)


def models(where: str, item: str = "shako") -> tuple[dict, ...]:
    """What the model may write for a move: the move, a new item, a delete, or a question."""
    return (
        {"do": "move", "item": item, "where": where},
        {"do": "give", "item": item, "where": where},
        {"do": "remove", "item": item},
        {"do": "ask", "question": "Which one?"},
    )


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class MoveToSharedStash(Sandbox):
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

    def give(self, where: str, **more) -> None:
        cmd = {"do": "give", "item": "shako", "rolls": "low", "where": where, **more}
        socks = f"{more['sockets']} socket " if "sockets" in more else ""
        self.write(self.read(f"give me a low roll {socks}shako in my {where}", cmd))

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

    def rows(self, owner: str = WHO) -> list[dict]:
        rows = self.mgr.run("items", {"owner": owner})["items"]
        return [i for i in rows if i["code"].strip() == SHAKO]

    def shakos(self) -> dict:
        """{place: (key, defense) of the shako there}. The worn one has 141 defense, the others 98."""
        out = {}
        for owner in (WHO, SHARED):
            for i in self.rows(owner):
                place = SHARED if owner == SHARED else i["where"].split()[0]
                self.assertNotIn(place, out)
                out[place] = i["key"], self.defense(owner, i["key"])
        return out

    def defense(self, owner: str, key: str) -> int:
        pv = self.mgr.run("item_edit_preview", {"owner": owner, "key": key})
        (row,) = [r for r in pv["rolls"] if r["key"] == "def"]
        return row["value"]

    def moved(self, request: str, src: str, dest: str, cmds) -> None:
        """Each of `cmds` plans the one move of the shako in `src` to `dest`; written, only that one moves."""
        old = self.shakos()
        for cmd in cmds:
            with self.subTest(request, do=cmd["do"]):
                plan = self.read(request, cmd)
                self.assertEqual([a.question for a in plan.asks], [])
                (step,) = plan.steps
                self.assertEqual(step.op, "item_move")
                self.assertEqual(step.args["owner"], SHARED if src == SHARED else WHO)
                self.assertEqual(step.args["key"], old[src][0])
                if dest == SHARED:
                    self.assertEqual(step.args["to_owner"], SHARED)
                    self.assertTrue(step.args["where"].startswith("shared:"))
                else:
                    self.assertEqual(step.args.get("to_owner", WHO), WHO)
                    self.assertEqual(step.args["where"], dest)
                files = {f: f.read_bytes() for f in self.save.iterdir() if f.is_file()}
                self.write(plan)
                new = {p: d for p, (_, d) in self.shakos().items()}
                want = {p: d for p, (_, d) in old.items() if p != src}
                self.assertEqual(new, {**want, dest: old[src][1]})
                for f, data in files.items():
                    f.write_bytes(data)

    # ------------------------------------------------------------ the shared stash is where it goes
    def test_in_the_shared_stash(self):
        self.assertEqual({p: d for p, (_, d) in self.shakos().items()}, LIE)
        for verb in VERBS:
            request = f"{verb} my shako in the shared stash"
            self.moved(request, "equipped", SHARED, models("shared stash"))

    def test_into_and_to(self):
        for request in (
            "put my shako into the shared stash",
            "move my shako to the shared stash",
        ):
            self.moved(request, "equipped", SHARED, models("shared stash"))

    # ------------------------------------------------------------ the shared stash is where it is
    def test_edit_the_one_there(self):
        self.give("shared stash")
        cmd = {"do": "edit", "item": "shako", "rolls": "perfect"}
        plan = self.read("make the shako in the shared stash perfect", cmd)
        (step,) = plan.steps
        key = self.shakos()[SHARED][0]
        self.assertEqual(
            (step.op, step.args["owner"], step.args["key"]), ("item_edit", SHARED, key)
        )
        self.write(plan)
        self.assertEqual(
            {p: d for p, (_, d) in self.shakos().items()}, {**LIE, SHARED: 141}
        )

    def test_a_rune_in_the_one_there(self):
        self.give("shared stash", sockets=1)
        cmd = {"do": "edit", "item": "shako", "fill": ["ber"]}
        plan = self.read("put a ber in the shako in the shared stash", cmd)
        (step,) = plan.steps
        key = self.shakos()[SHARED][0]
        self.assertEqual((step.args["owner"], step.args["key"]), (SHARED, key))
        self.write(plan)

    def only_the_shared_one(self, request: str, cmd: dict, op: str) -> dict:
        """The plan is one `op` on the shared stash's shako, and writing it leaves the worn one as it was."""
        old = self.shakos()
        (step,) = self.read(request, cmd).steps
        self.assertEqual(
            (step.op, step.args["owner"], step.args["key"]),
            (op, SHARED, old[SHARED][0]),
        )
        files = {f: f.read_bytes() for f in self.save.iterdir() if f.is_file()}
        self.write(self.read(request, cmd))
        new = self.shakos()
        self.assertEqual(new["equipped"], old["equipped"])
        for f, data in files.items():
            f.write_bytes(data)
        return new

    def no_own_spare(self) -> None:
        key = self.shakos()["stash"][0]
        self.mgr.run("item_remove", {"owner": WHO, "key": key})

    def test_delete_the_one_there(self):
        self.no_own_spare()
        remove = {"do": "remove", "item": "shako"}
        worn = self.shakos()
        for request in DELETES:  # none there: never the worn one instead
            with self.subTest(request, there=False):
                plan = self.read(request, remove)
                self.assertEqual(plan.steps, [])
                self.assertEqual([a.question for a in plan.asks], [NONE_THERE])
        self.assertEqual(self.shakos(), worn)
        self.give("shared stash")
        there = self.shakos()
        for request in DELETES:  # it may mean a move: asked, and the question names the shared one
            if request.endswith(" away"):
                continue
            with self.subTest(request, there=True):
                plan = self.read(request, remove)
                self.assertEqual(plan.steps, [])
                (ask,) = plan.asks
                self.assertIn("from the shared stash", ask.question)
        self.assertEqual(self.shakos(), there)
        for request in (
            "delete the shako in the shared stash",
            *(r for r in DELETES if r.endswith(" away")),
        ):
            with self.subTest(request):
                self.only_the_shared_one(request, remove, "item_remove")

    def test_keep_and_edit_the_one_there(self):
        self.no_own_spare()
        self.give("shared stash")
        cmd = {"do": "edit", "item": "shako", "ethereal": True}
        request = "keep the shako in the shared stash but make it ethereal"
        old = self.shakos()[SHARED]
        new = self.only_the_shared_one(request, cmd, "item_edit")
        self.assertNotEqual(new[SHARED], old)

    def test_the_shako_with_a_move_command(self):
        cmd = models("shared stash")[0]
        self.moved("put the shako in the shared stash", "equipped", SHARED, [cmd])

    def test_none_there(self):
        cmd = {"do": "edit", "item": "shako", "rolls": "perfect"}
        plan = self.read("make the shako in the shared stash perfect", cmd)
        self.assertEqual(plan.steps, [])
        self.assertEqual(
            [a.question for a in plan.asks],
            [NONE_THERE],
        )

    def test_out_of_the_shared_stash(self):
        self.give("shared stash")
        cmd = models("inventory")[0]
        for request in (
            "move the shako in the shared stash to my inventory",
            "put the shako from the shared stash in my inventory",
        ):
            self.moved(request, SHARED, "inventory", [cmd])

    # ------------------------------------------------------------ the character's own places
    def test_own_places(self):
        self.mgr.run(
            "item_remove",
            {"owner": WHO, "key": self.shakos()["stash"][0]},
        )
        for request in ("put my shako in my stash", "stash my shako"):
            self.moved(request, "equipped", "stash", models("stash"))
        # a move without its place (the request has no word for one) is asked back; the others are planned
        move, *others = models("inventory", "helm")
        self.moved("unequip my helm", "equipped", "inventory", others)
        self.assertEqual(self.read("unequip my helm", move).steps, [])

    def test_the_copy_in_another_place(self):
        """The one in the stash, never the worn copy in its place."""
        request = "put the shako in my stash in the shared stash"
        self.moved(request, "stash", SHARED, models("shared stash"))

    def test_a_new_one(self):
        plan = self.read("put a shako in my stash", models("stash")[1])
        (step,) = plan.steps
        self.assertNotEqual(step.op, "item_move")
        self.write(plan)
        self.assertEqual(len(self.rows()), 3)


class IsDestination(unittest.TestCase):
    """The text alone: where a move puts its item, or where the item is."""

    def test_shared_stash(self):
        for want, request in (
            (True, "i want to put my shako in the shared stash please"),
            (True, "put my torch and anni in the shared stash"),
            (True, "put my shako in the shared stash and make it ethereal"),
            (True, "put my helm on my merc and stash my shako in the shared stash"),
            (True, "take my shako off and put it in the shared stash"),
            (False, "put a ber in the shako in the shared stash"),
            (False, "move the shako in the shared stash to my stash"),
            (False, "put the shako in the shared stash on my merc"),
            (False, "stash my torch make the shako in the shared stash perfect"),
            (False, "stash my torch and delete shako in the shared stash"),
            (False, "put in my shako the ber in the shared stash"),
            (False, "in place of the shako in the shared stash"),
        ):
            with self.subTest(request):
                (m,) = [
                    m
                    for m in places.OWNED_PLACE.finditer(request)
                    if places.place_named(m.group("p")) == "shared stash"
                ]
                self.assertEqual(places.is_destination(request, *m.span()), want)

    def test_the_item_by_the_command(self):
        """ "the shako" or a bare "shako": where it goes for a move command only."""
        for verb in VERBS:
            for item in ("the shako", "shako"):
                request = f"{verb} {item} in the shared stash"
                (m,) = places.OWNED_PLACE.finditer(request)
                sure = verb in ("move", "transfer")
                with self.subTest(request):
                    self.assertEqual(places.is_destination(request, *m.span()), sure)
                    self.assertTrue(places.is_destination(request, *m.span(), True))

    def test_read_move(self):
        mv = places.read_move("put the shako in my bag in the shared stash")
        self.assertEqual(
            (mv.item, mv.source, mv.dest), ("shako", "inventory", "shared stash")
        )


if __name__ == "__main__":
    unittest.main()
