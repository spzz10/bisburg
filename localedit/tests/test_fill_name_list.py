"""A list of runes or gems named in one `fill` entry of an edit of an item the character already has ("put tal
thul ort amn in my monarch", "put shael shael in my monarch", "put two shaels in my monarch") becomes one name
per socket, while a single name, a plural without a number, an unknown name, or a pinned jewel keeps today's
behaviour."""

from __future__ import annotations

import random
import unittest

from localedit import engine
from localedit.resolve import Resolver
from pd2save.items import FLAG_ETHEREAL, FLAG_RUNEWORD

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox, assert_clean
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS = unittest.TestCase, str(e), False
else:
    NO_DATA = ""

WHO = "Ninety"
NAMES = "needs a whole table set (string.tbl)"
MONARCH, CROWN = "uit", "urn"
TAL, THUL, ORT, AMN = "r07", "r10", "r09", "r11"
SHAEL, PUL, UM, IST, BER = "r13", "r21", "r22", "r24", "r30"
TOPAZ, DIAMOND = "gpy", "gpw"


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class FillNameList(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.mgr.run("set_stats", {"name": WHO, "strength": 160})
        self.write(
            self.read(
                "give me a 4 socket monarch",
                {"do": "give", "item": "monarch", "sockets": 4},
            )
        )
        self.save_file = self.save / f"{WHO}.d2s"
        self.base_bytes = self.save_file.read_bytes()

    def reset(self) -> None:
        self.save_file.write_bytes(self.base_bytes)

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

    def asks(self, request: str, *cmds: dict):
        """The single Ask of a request that plans nothing."""
        plan = self.read(request, *cmds)
        self.assertEqual([s.line for s in plan.steps], [])
        self.assertEqual(len(plan.asks), 1, [a.question for a in plan.asks])
        return plan.asks[0]

    # Case 1
    def test_spirit_runes_in_monarch(self):
        request = "put tal thul ort amn in my monarch"
        for cmd in (
            {"do": "ask", "question": "?"},
            {"do": "edit", "item": "monarch"},
            {"do": "edit", "item": "monarch", "fill": ["tal thul ort amn"]},
            {
                "do": "edit",
                "item": "monarch",
                "fill": ["Tal Rune", "Thul Rune", "Ort Rune", "Amn Rune"],
            },
            {"do": "edit", "item": "monarch", "fill": ["tal", "thul", "ort", "amn"]},
        ):
            with self.subTest(cmd=cmd):
                self.reset()
                plan = self.read(request, cmd)
                self.assertEqual([a.question for a in plan.asks], [])
                self.assertEqual([s.op for s in plan.steps], ["item_edit"])
                self.assertIn("-> Spirit", plan.steps[0].line)
                it = self.check(self.write(plan), MONARCH, 4, TAL, THUL, ORT, AMN)
                self.assertTrue(it.flag(FLAG_RUNEWORD))

    # Case 2
    def test_repeated_rune_name(self):
        plan = self.read(
            "put shael shael in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.check(self.write(plan), MONARCH, 4, SHAEL, SHAEL)

    # Case 3
    def test_word_count_plural(self):
        plan = self.read(
            "put two shaels in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.check(self.write(plan), MONARCH, 4, SHAEL, SHAEL)

    # Case 4
    def test_two_distinct_runes(self):
        plan = self.read("put pul um in my monarch", {"do": "edit", "item": "monarch"})
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.check(self.write(plan), MONARCH, 4, PUL, UM)

    # Case 5
    def test_wrong_runeword_order_stays_monarch(self):
        plan = self.read(
            "put amn ort thul tal in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.assertNotIn("-> Spirit", plan.steps[0].line)
        it = self.check(self.write(plan), MONARCH, 4, AMN, ORT, THUL, TAL)
        self.assertFalse(it.flag(FLAG_RUNEWORD))

    # Case 6
    def test_repeated_multiword_gem(self):
        plan = self.read(
            "put perfect topaz perfect topaz in my monarch",
            {"do": "edit", "item": "monarch"},
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.check(self.write(plan), MONARCH, 4, TOPAZ, TOPAZ)

    # Case 7
    def test_unchanged_single_counted_comma_plural_and_facet(self):
        for request, inside, is_rw in (
            ("put a ber in my monarch", (BER,), False),
            ("put 3 ist in my monarch", (IST, IST, IST), False),
            ("put tal, thul, ort and amn in my monarch", (TAL, THUL, ORT, AMN), True),
            ("put perfect diamonds in my monarch", (DIAMOND,), False),
        ):
            with self.subTest(request=request):
                self.reset()
                plan = self.read(request, {"do": "edit", "item": "monarch"})
                self.assertEqual([a.question for a in plan.asks], [])
                self.assertEqual([s.op for s in plan.steps], ["item_edit"])
                it = self.check(self.write(plan), MONARCH, 4, *inside)
                self.assertEqual(bool(it.flag(FLAG_RUNEWORD)), is_rw)

        self.reset()
        ask = self.asks(
            "put a rainbow facet in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertIn("Which Rainbow Facet?", ask.question)
        self.assertGreater(len(ask.choices), 1)

    # Case 8
    def test_too_many_fillers_for_free_sockets(self):
        for request, count in (
            ("put ber ber ber ber ber in my monarch", 5),
            ("put ber ber ber ber ber ber ber in my monarch", 7),
        ):
            with self.subTest(request=request):
                before = self.save_file.read_bytes()
                ask = self.asks(request, {"do": "edit", "item": "monarch"})
                self.assertIn(f"has 4 free sockets, not {count}", ask.question)
                self.assertEqual(self.save_file.read_bytes(), before)

    # Case 9
    def test_combined_with_ethereal_in_one_step(self):
        plan = self.read(
            "put tal thul ort amn in my monarch and make it ethereal",
            {"do": "edit", "item": "monarch", "ethereal": True},
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.assertIn("-> Spirit", plan.steps[0].line)
        it = self.check(self.write(plan), MONARCH, 4, TAL, THUL, ORT, AMN)
        self.assertTrue(it.flag(FLAG_ETHEREAL))
        self.assertTrue(it.flag(FLAG_RUNEWORD))

    # Case 10
    def test_runeword_refused_and_corrupted_unique_keeps_corruption(self):
        # Complete Spirit refuses further socketing
        self.write(
            self.read(
                "put tal thul ort amn in my monarch",
                {
                    "do": "edit",
                    "item": "monarch",
                    "fill": ["tal", "thul", "ort", "amn"],
                },
            )
        )
        ask = self.asks("put tal thul in my spirit", {"do": "edit", "item": "spirit"})
        self.assertIn("is a runeword", ask.question)

        # Corrupted unique with 2 free sockets takes both Um Runes and keeps its corruption
        self.write(
            self.read(
                "give me a 2 socket crown of ages corrupted with 1 all skills",
                {
                    "do": "give",
                    "item": "crown of ages",
                    "sockets": 2,
                    "corrupt": "1 all skills",
                },
            )
        )
        plan = self.read(
            "put um um in my crown of ages", {"do": "edit", "item": "crown of ages"}
        )
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        self.check(self.write(plan), CROWN, 2, UM, UM)
        coa = next(
            i
            for i in self.mgr.run("items", {"owner": WHO})["items"]
            if i["code"].strip() == CROWN
        )
        pv = self.mgr.run(
            "item_edit_preview",
            {"owner": WHO, "key": coa["key"], "merc": False},
        )
        lines = pv["before"].get("lines") or []
        self.assertIn("Corrupted", lines)
        self.assertIn("+1 to All Skills", lines)

    def test_unknown_name_still_asks(self):
        ask = self.asks(
            "put blargleblargle in my monarch",
            {"do": "edit", "item": "monarch", "fill": ["blargleblargle"]},
        )
        self.assertIn("I don't know an item called", ask.question)

    def test_expanded_disambiguation_and_pinned_entry(self):
        ask = self.asks(
            "put two rainbow facets in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertIn("Which Rainbow Facet?", ask.question)
        self.assertTrue(ask.picks)
        self.assertEqual(len(ask.picks[0]["commands"][0]["fill"]), 2)

        # A clicked pin ("name @pin") is never split
        rv = Resolver(self.mgr)
        self.write(rv.resolve([{"do": "give", "item": "Rainbow Facet #392"}], WHO))
        self.write(
            self.read(
                "give me a magic jewel with 15 ias",
                {
                    "do": "forge",
                    "base": "jewel",
                    "quality": "magic",
                    "affixes": ["15 ias"],
                },
            )
        )
        ask = self.asks(
            "put tal jewel in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertTrue(ask.picks)
        picked = ask.picks[0]["commands"]
        self.assertEqual(len(picked[0]["fill"]), 2)
        self.assertIn(" @", picked[0]["fill"][1])
        plan = Resolver(self.mgr).resolve(picked, WHO)
        self.assertEqual([a.question for a in plan.asks], [])
        self.assertEqual([s.op for s in plan.steps], ["item_edit"])
        monarch = self.coded(self.write(plan), MONARCH)[0]
        self.assertEqual([c.code.strip() for c in monarch.children], [TAL, "jew"])

    def test_huge_repeat_count_is_capped(self):
        ask = self.asks(
            "put two 999999999 ber in my monarch", {"do": "edit", "item": "monarch"}
        )
        self.assertIn("has 4 free sockets, not 6", ask.question)

        plan = Resolver(self.mgr).resolve(
            [{"do": "edit", "item": "monarch", "fill": ["999999999 ber"]}], WHO
        )
        self.assertEqual([s.line for s in plan.steps], [])
        self.assertEqual(len(plan.asks), 1, [a.question for a in plan.asks])
        self.assertIn("has 4 free sockets, not 6", plan.asks[0].question)


if __name__ == "__main__":
    unittest.main()
