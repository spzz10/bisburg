"""A runeword made without a named base takes its base from every base the runeword can be made in, not from a
ranking cut to its first 10 (baserank.rank_bases top=None). The ranking is by damage or defense, so its head is
mostly two-handed or of one kind; the filters that come after it (the kind the player said, a one-handed weapon
or a shield for weapon set II, what the mercenary can use) now find a fitting base further down instead of
falling back to a wrong one or asking "Which base should X be made in?". A pick the first 10 already held is
the same as before. The base_rank tool still takes 1..TOP_MAX only."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import rehearse
from localedit.resolve import Resolver
from pd2save.gamedata import baserank
from pd2save.ops import Refused

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

_RANK = baserank.rank_bases


def _first_ten(
    t,
    item,
    by=None,
    ethereal="auto",
    char_class=None,
    max_str=None,
    top=baserank.TOP_DEFAULT,
):
    """rank_bases as the resolver called it before: every ranking cut to 10."""
    return _RANK(t, item, by, ethereal, char_class, max_str, 10 if top is None else top)


@unittest.skipIf(NO_DATA, NO_DATA)
class RunewordBaseChoice(Sandbox):
    def setUp(self):
        super().setUp()
        self.mgr.run("set_level", {"name": self.name, "level": 90})
        self.mgr.run("set_stats", {"name": self.name, "strength": 156})

    def base_of(self, step) -> str:
        spec = step.args.get("forge") or step.args.get("spec") or {}
        return spec["base"]

    def give(self, item: str) -> str:
        res = Resolver(self.mgr).resolve(
            [{"do": "give", "item": item}], self.name, f"give me a {item}"
        )
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual([s.op for s in res.steps], ["forge_item"])
        return self.base_of(res.steps[0])

    def test_cta_and_spirit_on_the_swap_are_a_one_hander_and_a_shield(self):
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "cta", "slot": "weapon swap"},
                {"do": "equip", "item": "spirit", "slot": "weapon swap"},
            ],
            self.name,
            "a cta and a spirit on my swap",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 2)
        self.assertTrue(all(s.args.get("weapon_set") == 2 for s in eq))
        cta, spirit = (self.base_of(s) for s in eq)
        self.assertTrue(TABLES.is_type(cta, "weap"))
        self.assertFalse(TABLES.item(cta).twohanded)
        self.assertTrue(TABLES.is_type(spirit, "shld"))

    def test_the_kind_said_beside_the_runeword_is_found_below_the_first_ten(self):
        self.mgr.run("set_stats", {"name": self.name, "dexterity": 120})
        cat = Resolver(self.mgr).cat
        for item, kind in (("cta mace", "mace"), ("beast scepter", "scepter")):
            with self.subTest(item=item):
                code = self.give(item)
                self.assertTrue(cat.is_kind(code, cat.kinds_in(kind)), code)

    def test_an_act_3_mercenary_gets_a_weapon_it_can_use(self):
        self.mgr.run("set_level", {"name": self.name, "level": 95})
        types = self.mgr._merc_types()
        act3 = next(
            k for k, v in types.items() if v["act"] == 3 and v["difficulty"] == 3
        )
        self.mgr.run("set_mercenary", {"name": self.name, "type": act3, "level": 90})
        for item in ("last wish", "call to arms"):
            with self.subTest(item=item):
                res = Resolver(self.mgr).resolve(
                    [{"do": "equip", "item": item, "merc": True}],
                    self.name,
                    f"put a {item} on my merc",
                )
                self.assertEqual([a.question for a in res.asks], [])
                self.assertEqual([s.op for s in res.steps], ["merc_equip"])

    def test_a_pick_within_the_first_ten_is_unchanged(self):
        self.mgr.run("set_stats", {"name": self.name, "dexterity": 120})
        for item in ("call to arms", "cta sword"):
            with self.subTest(item=item):
                now = self.give(item)
                with mock.patch.object(baserank, "rank_bases", _first_ten):
                    self.assertEqual(self.give(item), now)

    def test_a_kind_with_no_base_still_falls_back(self):
        cat = Resolver(self.mgr).cat
        code = self.give("cta wand")
        self.assertFalse(cat.is_kind(code, cat.kinds_in("wand")))
        self.assertEqual(code, self.give("call to arms"))

    def test_rank_bases_whole_list_and_the_tools_limit(self):
        def weapons(r: dict) -> list[str]:
            return [
                b["code"]
                for g in r["groups"]
                if g["kind"] == "weapons"
                for b in g["ranked"]
            ]

        every = weapons(baserank.rank_bases(TABLES, "Call to Arms", top=None))
        self.assertGreater(len(every), baserank.TOP_MAX)
        self.assertEqual(
            every[:10], weapons(baserank.rank_bases(TABLES, "Call to Arms", top=10))
        )
        for bad in (0, baserank.TOP_MAX + 1, True):
            with self.subTest(top=bad), self.assertRaises(ValueError):
                baserank.rank_bases(TABLES, "Call to Arms", top=bad)
        for bad in (baserank.TOP_MAX + 1, None):
            with self.subTest(tool_top=bad), self.assertRaises((Refused, ValueError)):
                self.mgr.run("base_rank", {"item": "Call to Arms", "top": bad})


if __name__ == "__main__":
    unittest.main()
