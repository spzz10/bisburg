"""A word inside a table name spelled in full belongs to the name: "ethereal edge" is the unique, "minion skull"
is not the mercenary's, "corrupted sorceress's ear" is neither corrupted nor the sorceress's, and "vidala's barb"
is not for the barbarian. The same words outside the name read as before."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import catalog, engine, ground
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, TABLES, Sandbox
except unittest.SkipTest as e:
    BASE_STRINGS, TABLES, Sandbox = False, None, unittest.TestCase
    NO_DATA = str(e)
else:
    NO_DATA = "" if BASE_STRINGS else "needs a whole table set (string.tbl)"

SELECTED = "PaladinHammerdi"
CHARS = [
    {"name": "Hammy", "class": "Paladin"},
    {"name": "Whirly", "class": "Barbarian"},
    {"name": "Trapper", "class": "Assassin"},
    {"name": "Bolty", "class": "Sorceress"},
]


@unittest.skipIf(NO_DATA, NO_DATA)
class NameWords(Sandbox):
    cat = catalog.Catalog(TABLES) if not NO_DATA else None

    def read(self, request: str, item: str, do: str = "give", **fields) -> dict:
        """The one grounded command when the model answers with `do` of `item`."""
        out, _ = ground.ground(
            request, [{"do": do, "item": item, **fields}], CHARS, self.cat
        )
        self.assertEqual(len(out), 1, request)
        return out[0]

    def plan(self, request: str, item: str, **fields) -> str:
        """The one line of the rehearsed plan, in a folder with one Barbarian; the plan asks nothing."""
        rv = Resolver(self.mgr)
        chars = rv.characters() + [CHARS[1]]
        reply = ([{"do": "give", "item": item, **fields}], {})
        with (
            mock.patch.object(engine.llm, "ask", return_value=reply),
            mock.patch.object(rv, "characters", return_value=chars),
        ):
            u = engine.understand(rv, request, SELECTED)
        self.assertIsNone(u.error)
        self.assertEqual(u.result.asks, [])
        self.assertEqual(len(u.result.steps), 1)
        return u.result.steps[0].line

    def test_names_in_a_text(self):
        f = self.cat.outside_names
        self.assertEqual(self.cat.names_in("2 minion skulls"), ["Minion Skull"])
        self.assertEqual(f("my merc's Minion Skulls, pls"), "my merc's zz zz, pls")
        self.assertEqual(f("vidala\u2019s barb for my barb"), "zz zz for my barb")
        self.assertEqual(f("eth edge, shako"), "eth edge, shako")

    def test_ethereal_edge_is_the_unique(self):
        for request in ("ethereal edge", "give me an ethereal edge"):
            for item, fields in (("ethereal edge", {}), ("edge", {"ethereal": True})):
                with self.subTest(request, item=item):
                    c = self.read(request, item, **fields)
                    self.assertEqual(c["item"].lower(), "ethereal edge")
                    self.assertNotIn("ethereal", c)
                    line = self.plan(request, item, **fields)
                    self.assertIn("Ethereal Edge (perfect rolls)", line)
                    self.assertIn(SELECTED, line)
        c = self.read("equip ethereal edge", "edge", "equip", ethereal=True)
        self.assertEqual(c, {"do": "equip", "item": "Ethereal Edge"})
        self.assertEqual(
            ground.plain_requests("ethereal edge", self.cat),
            [[{"do": "give", "item": "ethereal edge"}]],
        )

    def test_an_eth_word_beside_the_name(self):
        for item in ("ethereal edge", "edge", "eth ethereal edge"):
            with self.subTest(item):
                c = self.read("eth ethereal edge", item, ethereal=True)
                self.assertEqual(c["item"].lower(), "ethereal edge")
                self.assertIs(c["ethereal"], True)
        # another item's "eth" is not the unique's
        cmds = [{"do": "give", "item": i, "ethereal": True} for i in ("shako", "edge")]
        out, _ = ground.ground("eth shako and ethereal edge", cmds, CHARS, self.cat)
        self.assertEqual([c.get("ethereal") for c in out], [True, None])

    def test_minion_skull_is_not_the_mercenarys(self):
        want = {"do": "give", "item": "minion skull"}
        self.assertEqual(self.read("minion skull", "minion skull"), want)
        self.assertEqual(
            self.read("minion skull", "minion skull", "equip", merc=True), want
        )
        self.assertEqual(
            self.read("2 minion skulls", "minion skulls", count=2),
            {"do": "give", "item": "minion skulls", "count": 2},
        )
        self.assertIn(SELECTED, self.plan("minion skull", "minion skull"))

    def test_corrupted_ears_are_plain_items(self):
        ears = [
            e.name
            for e in self.cat.entries
            if e.name.startswith("Corrupted ") and e.name.endswith(" Ear")
        ]
        self.assertEqual(len(ears), 7)
        for ear in ears:
            with self.subTest(ear):
                cls = ear.split()[1].removesuffix("'s")
                c = self.read(ear.lower(), ear, character=cls, corrupt="random")
                self.assertEqual(c, {"do": "give", "item": ear})

    def test_a_class_word_in_a_name(self):
        for item, value in (
            ("vidala's barb", "Barbarian"),
            ("vidala's barb", "Whirly"),
            ("sanctuary of sin map", "Assassin"),
        ):
            with self.subTest(item, value=value):
                want = {"do": "give", "item": item}
                self.assertEqual(self.read(item, item), want)
                self.assertEqual(self.read(item, item, character=value), want)
        line = self.plan("vidala's barb", "vidala's barb")
        self.assertIn("Vidala's Barb", line)
        self.assertIn(SELECTED, line)

    def test_eth_rune(self):
        self.assertEqual(
            self.read("eth rune", "eth rune"), {"do": "give", "item": "eth rune"}
        )
        self.assertEqual(
            self.read("3 eth runes", "eth runes", count=3),
            {"do": "give", "item": "eth runes", "count": 3},
        )
        c = self.read("eth edge", "ethereal edge")  # no table name
        self.assertEqual(c, {"do": "give", "item": "edge", "ethereal": True})

    def test_the_same_words_outside_the_name(self):
        for request in ("give my merc a minion skull", "minion skull for my merc"):
            c = self.read(request, "minion skull")
            self.assertEqual((c["do"], c["merc"]), ("equip", True), request)
        for request in ("give my barb vidala's barb", "vidala's barb for my barb"):
            c = self.read(request, "vidala's barb")
            self.assertEqual(c["character"], "Whirly", request)
        self.assertEqual(self.read("corrupted shako", "shako")["corrupt"], "random")
        self.assertEqual(self.read("slam my shako", "shako")["do"], "corrupt")
        ear = "corrupted assassin's ear"
        self.assertEqual(self.read(f"delete the {ear}", ear, "remove")["do"], "remove")

    def test_without_a_catalog_nothing_changes(self):
        cmds = [{"do": "give", "item": "ethereal edge"}]
        out, _ = ground.ground("ethereal edge", cmds, CHARS)
        self.assertEqual(out, [{"do": "give", "item": "edge", "ethereal": True}])


if __name__ == "__main__":
    unittest.main()
