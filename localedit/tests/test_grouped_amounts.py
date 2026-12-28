"""A gold amount written in groups of three digits is that amount, whatever separates the groups or follows it."""

import re
import unittest

from localedit import ground

CHARS = [
    {"name": "PaladinHammerdi", "class": "Paladin", "level": 75},
    {"name": "Phasinghydravid", "class": "Sorceress", "level": 96},
    {"name": "Bonelord", "class": "Necromancer", "level": 80},
]


def g(request: str, cmds: list[dict]) -> list[dict]:
    return ground.ground(request, cmds, CHARS)[0]


class GroupedAmounts(unittest.TestCase):
    def test_gold_is_the_amount_written(self):
        for request, n in (
            ("set my gold to 1,000,000.", 1000000),
            ("set my gold to 2,500,000.", 2500000),
            ("Please set gold to 1,000,000. Thanks!", 1000000),
            ("gold 250,000.", 250000),
            ("set gold to 1,000,000!", 1000000),
            ("give me 1 000 000 gold", 1000000),
            ("give me 2 500 000 gold", 2500000),
            ("give me 250 000 gold", 250000),
            ("give me 1\u00a0000\u00a0000 gold", 1000000),
            ("give me 1\u2009000\u2009000 gold", 1000000),
            ("give me 1\u202f000\u202f000 gold", 1000000),
            ("give me 1.000.000 gold", 1000000),
            ("give me 10.000 gold", 10000),
            ("give me 1'000'000 gold", 1000000),
            ("give me 1\u2019000\u2019000 gold", 1000000),
        ):
            for model in (n, 7):
                with self.subTest(request=request, model=model):
                    out = g(request, [{"do": "gold", "gold": model}])
                    self.assertEqual([c.get("do") for c in out], ["gold"])
                    self.assertEqual(out[0].get("gold"), n)
                    self.assertNotIn("stash_gold", out[0])

    def test_stash_and_level_beside_the_amount(self):
        out = g("stash gold 10,000,000.", [{"do": "gold", "stash_gold": 10000000}])
        self.assertEqual([c.get("stash_gold") for c in out], [10000000])
        out = g(
            "level 90 and gold to 2,000,000.",
            [{"do": "level", "level": 90}, {"do": "gold", "gold": 2000000}],
        )
        self.assertEqual([c["do"] for c in out], ["level", "gold"])
        self.assertEqual((out[0]["level"], out[1]["gold"]), (90, 2000000))

    def test_an_amount_for_each_character(self):
        want = [("Phasinghydravid", 2000000), ("Bonelord", 1000000)]
        for request in (
            "give my sorc 2,000,000 and my necro 1,000,000.",
            "give my sorc 2m and my necro 1m.",
            "2,000,000 for my sorc, 1,000,000 for my necro.",
        ):
            with self.subTest(request=request):
                raw = ground.number_words(request)
                self.assertEqual(ground._gold_pairs(raw, CHARS), want)

    def test_a_comma_inside_a_number_splits_nothing(self):
        for text, parts in (
            ("increase my gold by 1,000,000.", 1),
            ("add 1,000,000, level 90", 2),
            ("skills 20,20,20", 3),
        ):
            with self.subTest(text=text):
                self.assertEqual(len(re.split(ground._COMMA, text)), parts)

    def test_amounts_read_as_before(self):
        for text, want in (
            ("1.5m gold", [1500000]),
            ("2,5m gold", [2500000]),
            ("1.250m", [1250000]),
            ("1.500 million", [1500000]),
            ("0.5m gold", [500000]),
            ("half a million gold", [500000]),
            ("50k gold", [50000]),
            ("12,5k", [12500]),
            ("1,000,000", [1000000]),
            ("1,000,000 gold", [1000000]),
            ("set my stash gold to 2.5 million", [2500000]),
        ):
            with self.subTest(text=text):
                self.assertEqual(ground.amounts(text), want)

    def test_separate_numbers_stay_separate(self):
        for text in (
            "lvl 90 200 vit",
            "lvl 99 100 str",
            "str dex vit 200 200 200",
            "skills 20,20,20",
            "a 20/20 torch",
            "3 5/5 facets",
            "2 500 gold",
        ):
            with self.subTest(text=text):
                self.assertEqual(ground.plain_numbers(text), text)
        cmds = [{"do": "level", "level": 90}, {"do": "stats", "vitality": 200}]
        self.assertEqual(g("lvl 90 200 vit", [dict(c) for c in cmds]), cmds)


if __name__ == "__main__":
    unittest.main()
