"""Find in saves: a plural word finds what its singular finds ("charms", "keys of terror"), and a group name finds
every piece of the group ("perfect gems" has seven, the Perfect Skull last)."""

from __future__ import annotations

import unittest

from pd2save import find

# no test data: the App test is skipped, the matcher test still runs
try:
    from localedit.tests.support import BASE_STRINGS, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

NAMES = "needs a whole table set (string.tbl)"
SKULL = "Perfect Skull (old)"


def entry(code: str, name: str, base: str = "", quality: str = "normal") -> dict:
    return {
        "code": code,
        "name": name,
        "base": base or name,
        "quality": quality,
        "owner": "A",
    }


ENTRIES = [
    entry("cm1", "Small Charm", quality="magic"),
    entry("r30", "Ber Rune"),
    entry("cm2", "Hellfire Torch", "Large Charm", "unique"),
    entry("am1", "Rune Bow"),
    entry("gpr", "Perfect Ruby"),
    entry("xx1", "Glass Orb"),
    entry("xx2", "Island Runner"),
    entry("xx3", "Run Glas"),
]


class Matcher(unittest.TestCase):
    def test_plural_words(self):
        for query, want in (
            ("charms", {"Small Charm", "Hellfire Torch"}),
            ("torches", {"Hellfire Torch"}),
            ("uniques", {"Hellfire Torch"}),
            ("rubies", {"Perfect Ruby"}),
            ("perfect rubies", {"Perfect Ruby"}),
            ("glass", {"Glass Orb"}),  # "ss" is no plural
            ("is", {"Island Runner"}),  # too short for one
            ("runners", {"Island Runner"}),
        ):
            with self.subTest(query):
                got = find.search(ENTRIES, query)["results"]
                self.assertEqual({e["name"] for e in got}, want)
        runes = {e["name"] for e in find.search(ENTRIES, "runes")["results"]}
        self.assertLessEqual({"Ber Rune", "Rune Bow"}, runes)
        self.assertNotIn("Island Runner", runes)


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class FindInSaves(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        from localedit import app as appmod

        self.app = appmod.App(
            port=0,
            save_dir=str(self.save),
            data_dir=str(self.tmp / "editor"),
            model_url="http://127.0.0.1:9",
        )
        self.app.mgr = self.mgr  # the fixture's tables, not an install's
        self.app.problem = ""
        self.app.warm()

    def tearDown(self) -> None:
        self.app.trial.close()
        super().tearDown()

    def test_plurals_and_whole_groups(self):
        for plural, singular in (
            ("charms", "charm"),
            ("potions", "potion"),
            ("uniques", "unique"),
            ("runewords", "runeword"),
            ("essences", "essence"),
            ("torches", "torch"),
            ("keys of terror", "key of terror"),
        ):
            with self.subTest(plural):
                total = self.app.find_in_saves(plural)["total"]
                self.assertGreater(total, 0)
                self.assertEqual(total, self.app.find_in_saves(singular)["total"])
        runes = self.app.find_in_saves("runes")
        self.assertGreater(runes["total"], 8)
        self.assertIn("Ber Rune", [r["name"] for r in runes["results"]])
        for q in ("perfect gems", "pgems"):
            with self.subTest(q):
                got = self.app.find_in_saves(q)["results"]
                self.assertIn(SKULL, [r["name"] for r in got])
        self.assertEqual(self.app.find_in_saves("soj")["total"], 2)


if __name__ == "__main__":
    unittest.main()
