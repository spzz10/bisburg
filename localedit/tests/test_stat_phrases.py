""" "magic find", "gold find", "xp" and fr/cr/lr/pr name a stat in chat when an item is edited, made or corrupted,
and a map's own "Magic and Gold Find" line is still the one those words choose there."""

from __future__ import annotations

import unittest

from localedit import engine, itemwords
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, TABLES, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "Ninety"


class Pick(unittest.TestCase):
    GHEED = [
        ("gold", ["160% Extra Gold from Monsters"]),
        ("vendor", ["Reduces all Vendor Prices 15%"]),
        ("magic", ["40% Better Chance of Getting Magic Items"]),
    ]
    MAP = [
        ("density", ["+30% Monster Density"]),
        ("find", ["Magic and Gold Find: +20%"]),
        ("exp", ["+10% to Experience Gained"]),
    ]

    def test_find(self):
        for said, want in (
            ("magic find", "magic"),
            ("Magic Find 40", "magic"),
            ("gold find", "gold"),
        ):
            self.assertEqual(itemwords.pick(said, self.GHEED), [want], said)

    def test_find_on_a_map_is_its_own_line(self):
        for said in ("magic find", "gold find"):
            self.assertEqual(itemwords.pick(said, self.MAP), ["find"], said)
        # also beside a line the rewritten words would fit
        both = self.MAP + self.GHEED
        self.assertEqual(itemwords.pick("magic find", both), ["find"])

    def test_resists(self):
        for said, name in (
            ("fr", "Fire"),
            ("cr", "Cold"),
            ("lr", "Lightning"),
            ("pr", "Poison"),
        ):
            cands = [
                ("max", [f"+5% to Maximum {name} Resist"]),
                ("plain", [f"{name} Resist +30%"]),
                ("all", ["All Resistances +20"]),
            ]
            self.assertEqual(itemwords.pick(said, cands), ["plain"], said)
            self.assertEqual(itemwords.pick(f"max {said}", cands), ["max"], said)

    def test_experience(self):
        for said in ("xp", "exp", "10 xp"):
            self.assertEqual(itemwords.pick(said, self.MAP), ["exp"], said)

    def test_numbers_survive(self):
        cands = [(n, [f"Fire Resist +{n}%"]) for n in (10, 20, 30)]
        for said in ("20 fr", "20fr", "fr 20", "+20% FR"):
            self.assertEqual(itemwords.pick(said, cands), [20], said)
        self.assertEqual(itemwords.pick("fr", cands), [30])

    def test_whole_request(self):
        said = "slam it for magic find"
        self.assertEqual(itemwords.pick(said, self.GHEED, strict=False), ["magic"])

    def test_no_match(self):
        for said in ("banana", "find", "frost", "", "fr"):
            self.assertEqual(itemwords.pick(said, self.GHEED), [], said)


@unittest.skipIf(NO_DATA, NO_DATA)
class Chat(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )

    def unique(self, *names: str) -> int:
        for i, r in enumerate(TABLES.uniques):
            if r.get("index") in names:
                return i
        self.skipTest(f"the tables have no {names[0]}")

    def make(self, uid: int):
        spec = {"quality": "unique", "id": uid}
        self.mgr.run("forge_item", {"owner": WHO, "spec": spec, "where": "inventory"})

    def step(self, request: str, cmd: dict, op: str):
        """The one step of a plan without a question."""
        rv = Resolver(self.mgr)
        res = engine._read(rv, request, WHO, True, rv.characters(), [cmd], {}).result
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual([s.op for s in res.steps], [op])
        return res.steps[0]

    def test_edit(self):
        self.make(self.unique("Wartraveler", "War Traveler"))

        def changes(stat):
            cmd = {
                "do": "edit",
                "item": "war traveler",
                "set": [{"stat": stat, "value": 40}],
            }
            said = f"set {stat} to 40 on my war traveler"
            return self.step(said, cmd, "item_edit").args["changes"]

        got = changes("magic find")
        self.assertEqual(list(got["rolls"].values()), [40])
        self.assertEqual(got, changes("mf"))

    def test_new_item(self):
        self.unique("Wartraveler", "War Traveler")

        def rolls(stat):
            cmd = {"do": "give", "item": "war traveler"}
            said = f"make a war traveler with 40 {stat}"
            return self.step(said, cmd, "forge_item").args["spec"]["rolls"]

        got = rolls("magic find")
        self.assertEqual(list(got.values()), [40])
        self.assertEqual(got, rolls("mf"))

    def test_corrupt(self):
        self.make(self.unique("Harlequin Crest", "Shako"))

        def outcome(stat):
            cmd = {"do": "corrupt", "item": "shako", "outcome": stat}
            said = f"corrupt my shako with {stat}"
            return self.step(said, cmd, "item_edit").args["changes"]["corrupt"]

        self.assertEqual(outcome("magic find"), outcome("mf"))


if __name__ == "__main__":
    unittest.main()
