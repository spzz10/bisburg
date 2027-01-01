"""A runeword weapon paired with a shield in one request chooses its best one-handed weapon base so both items
end up held on the character's main hands, whichever command comes first.

A single runeword alone, a named base, and mercenary equips stay unchanged.
"""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import rehearse
from localedit.resolve import Resolver

# no test data or trimmed tables without string tables: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, TABLES, Sandbox
except unittest.SkipTest as e:
    BASE_STRINGS, TABLES, Sandbox, NO_DATA = False, None, unittest.TestCase, str(e)
else:
    NO_DATA = "" if BASE_STRINGS else "needs a whole table set (string.tbl)"


@unittest.skipIf(NO_DATA, NO_DATA)
class WeaponBesideShield(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.run("set_level", {"name": self.name, "level": 90})
        self.mgr.run(
            "set_stats", {"name": self.name, "strength": 160, "dexterity": 140}
        )

    def _base_of(self, step) -> str:
        spec = step.args.get("forge") or step.args.get("spec") or {}
        return spec["base"]

    def _held_by_where(self) -> dict[str, dict]:
        return {
            h["where"]: h
            for h in self.mgr.run("items", {"owner": self.name})["items"]
            if h.get("where") in ("equipped right hand", "equipped left hand")
        }

    def test_hoto_then_spirit_picks_one_handed_base_and_holds_both(self):
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [{"do": "equip", "item": "hoto"}, {"do": "equip", "item": "spirit"}],
            self.name,
            "equip hoto and spirit",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 2)
        hoto_base = self._base_of(eq[0])
        self.assertTrue(TABLES.is_type(hoto_base, "weap"))
        self.assertFalse(TABLES.item(hoto_base).twohanded)
        for s in plan.steps:
            self.mgr.run(s.op, s.args)
        held = self._held_by_where()
        self.assertIn("equipped right hand", held)
        self.assertIn("equipped left hand", held)
        self.assertIn("Heart of the Oak", held["equipped right hand"]["name"])
        self.assertEqual(held["equipped right hand"]["code"], hoto_base)
        self.assertTrue(TABLES.is_type(held["equipped left hand"]["code"], "shld"))

    def test_spirit_then_hoto_gives_same_end_state(self):
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [{"do": "equip", "item": "spirit"}, {"do": "equip", "item": "hoto"}],
            self.name,
            "equip spirit and hoto",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 2)
        hoto_base = self._base_of(eq[1])
        self.assertTrue(TABLES.is_type(hoto_base, "weap"))
        self.assertFalse(TABLES.item(hoto_base).twohanded)
        for s in plan.steps:
            self.mgr.run(s.op, s.args)
        held = self._held_by_where()
        self.assertIn("equipped right hand", held)
        self.assertIn("equipped left hand", held)
        self.assertIn("Heart of the Oak", held["equipped right hand"]["name"])
        self.assertEqual(held["equipped right hand"]["code"], hoto_base)
        self.assertTrue(TABLES.is_type(held["equipped left hand"]["code"], "shld"))

    def test_hoto_alone_keeps_default_base(self):
        rv = Resolver(self.mgr)
        self.assertFalse(rv._beside_shield)
        e = rv.cat.find("hoto").entry
        sm = rv._summary(self.name)
        st = sm["stats"]
        pts = int(st.get("statpts") or 0)
        cmd = {"do": "equip", "item": "hoto"}
        spec, _ = rv._runeword_spec(
            e,
            None,
            sm["summary"]["class"],
            None,
            None,
            st.get("strength"),
            None,
            (st.get("strength") or 0) + pts,
            cmd,
        )
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [cmd],
            self.name,
            "equip hoto",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 1)
        self.assertEqual(self._base_of(eq[0]), spec["base"])

    def test_named_two_handed_base_beside_shield_asks_which(self):
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "hoto", "base": "archon staff"},
                {"do": "equip", "item": "spirit"},
            ],
            self.name,
            "equip hoto in an archon staff and spirit",
        )
        # the staff takes both hands: neither item silently takes the other off, and its base stays as named
        self.assertEqual(plan.steps, [])
        self.assertEqual(len(plan.asks), 1)
        self.assertIn("can't both be held", plan.asks[0].question)
        self.assertEqual(
            [p["commands"] for p in plan.asks[0].picks],
            [
                [{"do": "equip", "item": "hoto", "base": "archon staff"}],
                [{"do": "equip", "item": "spirit"}],
            ],
        )

    def test_merc_equip_beside_character_shield_is_unaffected(self):
        self.mgr.run("set_level", {"name": self.name, "level": 95})
        types = self.mgr._merc_types()
        act5 = next(
            k for k, v in types.items() if v["act"] == 5 and v["difficulty"] == 3
        )
        self.mgr.run("set_mercenary", {"name": self.name, "type": act5, "level": 90})

        alone = rehearse.rehearse(
            Resolver(self.mgr),
            [{"do": "equip", "item": "oath", "merc": True}],
            self.name,
            "put an oath on my merc",
        )
        self.assertEqual([a.question for a in alone.asks], [])
        alone_merc = [s for s in alone.steps if s.op == "merc_equip"]
        self.assertEqual(len(alone_merc), 1)
        alone_base = self._base_of(alone_merc[0])
        self.assertTrue(TABLES.item(alone_base).twohanded)

        paired = rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "oath", "merc": True},
                {"do": "equip", "item": "spirit"},
            ],
            self.name,
            "put an oath on my merc and equip spirit",
        )
        self.assertEqual([a.question for a in paired.asks], [])
        paired_merc = [s for s in paired.steps if s.op == "merc_equip"]
        self.assertEqual(len(paired_merc), 1)
        self.assertEqual(self._base_of(paired_merc[0]), alone_base)

    def test_explicit_and_implicit_selected_character_pair_together(self):
        plan = rehearse.rehearse(
            Resolver(self.mgr),
            [
                {"do": "equip", "item": "hoto", "character": self.name},
                {"do": "equip", "item": "spirit"},
            ],
            self.name,
            "equip hoto and spirit",
        )
        self.assertEqual([a.question for a in plan.asks], [])
        eq = [s for s in plan.steps if s.op == "equip_item"]
        self.assertEqual(len(eq), 2)
        hoto_base = self._base_of(eq[0])
        self.assertTrue(TABLES.is_type(hoto_base, "weap"))
        self.assertFalse(TABLES.item(hoto_base).twohanded)
        for s in plan.steps:
            self.mgr.run(s.op, s.args)
        held = self._held_by_where()
        self.assertIn("equipped right hand", held)
        self.assertIn("equipped left hand", held)
        self.assertIn("Heart of the Oak", held["equipped right hand"]["name"])
        self.assertEqual(held["equipped right hand"]["code"], hoto_base)
        self.assertTrue(TABLES.is_type(held["equipped left hand"]["code"], "shld"))

    def test_lookahead_runs_at_most_once_per_command(self):
        cmds = [
            {"do": "equip", "item": "enigma"},
            {"do": "equip", "item": "hoto"},
            {"do": "equip", "item": "cta"},
            {"do": "equip", "item": "grief"},
            {"do": "equip", "item": "fortitude"},
            {"do": "equip", "item": "shako"},
            {"do": "equip", "item": "mara"},
            {"do": "equip", "item": "soj"},
        ]
        calls: list[dict] = []
        orig = Resolver._is_shield_cmd

        def counting(rv_self: Resolver, c: dict) -> bool:
            calls.append(c)
            return orig(rv_self, c)

        with mock.patch.object(Resolver, "_is_shield_cmd", counting):
            rehearse.rehearse(
                Resolver(self.mgr),
                cmds,
                self.name,
                "equip enigma, hoto, cta, grief, fortitude, shako, mara, soj",
            )
        self.assertTrue(calls)
        self.assertLessEqual(len(calls), len(cmds))
        self.assertEqual(len({id(c) for c in calls}), len(calls))

    def test_request_without_bare_runeword_weapon_never_calls_shield_lookahead(self):
        cmds = [
            {"do": "equip", "item": "shako"},
            {"do": "equip", "item": "stormshield"},
            {"do": "equip", "item": "mara"},
            {"do": "equip", "item": "hoto", "base": "archon staff"},
            {"do": "equip", "item": "hoto staff"},
        ]
        calls: list[dict] = []
        orig = Resolver._is_shield_cmd

        def counting(rv_self: Resolver, c: dict) -> bool:
            calls.append(c)
            return orig(rv_self, c)

        with mock.patch.object(Resolver, "_is_shield_cmd", counting):
            rehearse.rehearse(
                Resolver(self.mgr),
                cmds,
                self.name,
                "equip shako, stormshield, mara, hoto in an archon staff, hoto staff",
            )
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
