"""A new unique or set item that rolls its own sockets is made with any count of that roll ("a tomb reaver with 3
sockets"), not only with the highest."""

from __future__ import annotations

import random
import unittest

from localedit import engine
from localedit.commands import MAX_SOCKETS
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "Ninety"
REAVER = "tomb reaver"
ROLLS = {"perfect": "perfect", "low": "lowest", "random": "random"}
CORRUPTION = "-10% to Enemy Fire Resistance"


@unittest.skipIf(NO_DATA, NO_DATA)
class NewItemSocketRoll(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.rv = Resolver(self.mgr)

    def step(self, sockets, item=REAVER, do="give", **more):
        """The last step of a plan without a question."""
        return self.steps(sockets, item, do, **more)[-1]

    def steps(self, sockets, item=REAVER, do="give", **more) -> list:
        if not self.rv.cat.find(item, ("unique", "set")).ok:
            self.skipTest(f"no {item} in these tables")
        cmd = {"do": do, "item": item, "sockets": sockets, **more}
        count = "max" if sockets == MAX_SOCKETS else sockets
        who = "my merc" if more.get("merc") else "me"
        what = f"{more['count']} {item}s" if "count" in more else f"a {item}"
        # what the words do not say is dropped from the command
        request = f"{do} {who} {what} with {count} sockets"
        if "rolls" in more:
            request += f" and {ROLLS[more['rolls']]} rolls"
        if "corrupt" in more:
            request += f", corrupted with {more['corrupt']}"
        chars = self.rv.characters()
        res = engine._read(self.rv, request, WHO, True, chars, [cmd], {}).result
        self.assertEqual([a.question for a in res.asks], [])
        return res.steps

    def built(self, step) -> dict:
        """The forge's view of the step's item."""
        spec = step.args.get("spec") or step.args["forge"]
        return self.mgr.run("forge_preview", {"spec": spec})

    def check(self, want: int, step) -> dict:
        pv = self.built(step)
        self.assertEqual(pv["item"]["sockets"], want, step.line)
        self.assertIn(f"{want} sockets", step.line)
        self.assertNotIn("not added", step.line)
        return pv

    def rolls(self, pv: dict) -> dict:
        return {r["property"]: r for r in pv["rolls"] if r["source"] != "corruption"}

    def test_every_count_of_the_roll(self):
        for mode in (None, "perfect", "low"):
            for n in (3, 4, 5):
                with self.subTest(mode=mode, n=n):
                    more = {"rolls": mode} if mode else {}
                    rolls = self.rolls(self.check(n, self.step(n, **more)))
                    others = [r for p, r in rolls.items() if p != "sock"]
                    self.assertTrue(others)
                    if mode != "low":
                        self.assertTrue(all(r["perfect"] for r in others))
                    else:
                        self.assertFalse(any(r["perfect"] for r in others))

    def test_random_rolls(self):
        state = random.getstate()
        self.addCleanup(random.setstate, state)
        rolled = set()
        # 20 tries, each copy with its own rolls: most of a request's time is finding the item
        for seed in range(4):
            random.seed(seed)
            steps = self.steps(4, rolls="random", count=5)
            self.assertEqual(len(steps), 5)
            for step in steps:
                self.check(4, step)
                rolled.add(tuple(sorted(step.args["spec"]["rolls"].items())))
        self.assertGreater(len(rolled), 1)

    def test_count_outside_the_roll(self):
        for item, n, can in (
            (REAVER, 6, "3, 4 or 5"),
            ("crown of ages", 1, "2 or 3"),
        ):
            with self.subTest(item):
                step = self.step(n, item)
                self.assertIn(f"not added: it can have {can}", step.line)
                self.assertNotEqual(self.built(step)["item"]["sockets"], n)

    def test_with_a_chosen_stat(self):
        for mode in ("perfect", "low", "random"):
            with self.subTest(mode):
                chosen = [{"stat": "magic find", "value": 60}]
                step = self.step(4, rolls=mode, set=chosen)
                pv = self.check(4, step)
                self.assertEqual(self.rolls(pv)["mag%"]["value"], 60)
                self.assertIn(f"; other rolls {ROLLS[mode]}", step.line)

    def corrupted(self, pv: dict) -> None:
        cid = pv["spec"]["corruption"]
        lines = [c["lines"] for c in pv["corruptions"] if c["id"] == cid]
        self.assertEqual(lines, [[CORRUPTION]])

    def test_with_a_corruption(self):
        for mode in ("perfect", "low", "random"):
            with self.subTest(mode):
                step = self.step(4, rolls=mode, corrupt=CORRUPTION)
                self.corrupted(self.check(4, step))
        step = self.step(6, corrupt=CORRUPTION)
        self.assertIn("not added: it can have 3, 4 or 5", step.line)
        self.corrupted(self.built(step))

    def test_max_sockets(self):
        for mode in ("perfect", "low", "random"):
            with self.subTest(mode):
                self.check(5, self.step(MAX_SOCKETS, rolls=mode))

    def test_set_item(self):
        self.check(4, self.step(4, "griswold's redemption"))

    def test_equip(self):
        step = self.step(4, do="equip", rolls="low")
        self.assertEqual(step.op, "equip_item")
        self.check(4, step)

    def test_equip_on_the_mercenary(self):
        self.mgr.run("set_mercenary", {"name": WHO, "type": 6, "level": 88})
        step = self.step(3, do="equip", merc=True)
        self.assertEqual(step.op, "merc_equip")
        self.check(3, step)

    def test_no_socket_roll_as_before(self):
        spec = self.step(2, "harlequin crest").args["spec"]
        self.assertEqual(spec["sockets"], 2)
        self.assertNotIn("rolls", spec)


if __name__ == "__main__":
    unittest.main()
