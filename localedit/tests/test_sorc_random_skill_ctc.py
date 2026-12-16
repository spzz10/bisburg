"""PD2's Properties.txt func 25 (sorc-skill-rand-ctc, Ormus' Robes): the roll is an index into 20 Sorceress
skills; the item gets +par to that skill (item_singleskill) and a chance to cast it when casting
(item_skilloncast). A skill with a cooldown casts at 67% of the chance (min column); the level (max column)
drops by one for every 6 required levels past 6, each division toward zero. The Season 14 armory recorded
Ormus' Robes with Chain Lightning 12% level 23, Combustion 8% level 23, Fire Wall 8% level 25 and Frozen Orb
12% level 22: what these rules give with min 12, max 26."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from pd2save import forge

# no test data: the tests that need the installed tables are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES
except unittest.SkipTest as e:
    TABLES, NO_DATA = None, str(e)
else:
    NO_DATA = ""

# Season 14 Skills.txt: (id, name, reqlevel, delay) of func 25's skills, in its order
S14_SKILLS = (
    (39, "Ice Bolt", 1, 0),
    (45, "Ice Blast", 6, 0),
    (44, "Frost Nova", 6, 0),
    (55, "Glacial Spike", 18, 0),
    (59, "Blizzard", 24, 23),
    (369, "Ice Barrage", 24, 0),
    (64, "Frozen Orb", 30, 0),
    (38, "Charged Bolt", 1, 0),
    (49, "Lightning", 12, 0),
    (48, "Nova", 12, 0),
    (53, "Chain Lightning", 24, 0),
    (43, "Telekinesis", 1, 0),
    (36, "Fire Bolt", 1, 0),
    (47, "Fire Ball", 12, 0),
    (46, "Blaze", 6, 50),
    (51, "Fire Wall", 12, 38),
    (56, "Meteor", 24, 13),
    (383, "Lesser Hydra", 12, 0),
    (62, "Hydra", 30, 0),
    (376, "Combustion", 24, 63),
)

# (chance, level) each skill casts at on Ormus' Robes (min 12, max 26)
ORMUS = {
    39: (12, 26),
    45: (12, 26),
    44: (12, 26),
    55: (12, 24),
    59: (8, 23),
    369: (12, 23),
    64: (12, 22),
    38: (12, 26),
    49: (12, 25),
    48: (12, 25),
    53: (12, 23),
    43: (12, 26),
    36: (12, 26),
    47: (12, 25),
    46: (8, 26),
    51: (8, 25),
    56: (8, 23),
    383: (12, 25),
    62: (12, 22),
    376: (8, 23),
}

_STATS = {"item_singleskill": (107, 9), "item_skilloncast": (200, 16)}


def _mini_tables():
    """Just what func 25 reads: Skills.txt's reqlevel and delay, its Properties.txt row and two stats."""

    def stat(name):
        if name not in _STATS:
            return None
        sid, bits = _STATS[name]
        return SimpleNamespace(id=sid, name=name, param_bits=bits)

    return SimpleNamespace(
        skills={
            sid: {"skill": name, "reqlevel": str(req), "delay": str(d) if d else ""}
            for sid, name, req, d in S14_SKILLS
        },
        properties={
            "sorc-skill-rand-ctc": {"code": "sorc-skill-rand-ctc", "func1": "25"}
        },
        stat=stat,
    )


class SorcRandomSkillMath(unittest.TestCase):
    """No test data needed: the rules on a minimal table set."""

    def test_skill_list_is_the_s14_order(self):
        self.assertEqual(forge.SORC_RANDOM_SKILLS, tuple(s[0] for s in S14_SKILLS))

    def test_every_skill_casts_at_its_chance_and_level(self):
        t = _mini_tables()
        got = {
            sid: forge.sorc_random_skill_ctc(t, sid, 12, 26)
            for sid in forge.SORC_RANDOM_SKILLS
        }
        self.assertEqual(got, ORMUS)

    def test_unknown_skill_keeps_the_row_values(self):
        self.assertEqual(
            forge.sorc_random_skill_ctc(_mini_tables(), 9999, 12, 26), (12, 26)
        )

    def test_prop_rolls_an_index_and_keeps_min_max(self):
        t = _mini_tables()
        for par in ("2", "0"):
            p = forge.Prop(t, "sorc-skill-rand-ctc", par, 12, 26, "u7", "test")
            self.assertEqual((p.lo, p.hi, p.min, p.max), (0, 19, 12, 26))
            self.assertTrue(p.rolls())

    def test_stats_give_the_skill_and_its_cast_chance(self):
        t = _mini_tables()
        p = forge.Prop(t, "sorc-skill-rand-ctc", "2", 12, 26, "u7", "test")
        for v, (sid, *_rest) in enumerate(S14_SKILLS):
            out: dict = {}
            p.stats(t, None, False, v, 85, out, {})
            chance, lvl = ORMUS[sid]
            self.assertEqual(out, {(107, sid): 2, (200, (sid << 6) | lvl): chance}, sid)

    def test_no_par_gives_no_skill_bonus(self):
        t = _mini_tables()
        p = forge.Prop(t, "sorc-skill-rand-ctc", "", 12, 26, "u7", "test")
        out: dict = {}
        p.stats(t, None, False, 6, 85, out, {})
        self.assertEqual(out, {(200, (64 << 6) | 22): 12})


def _stats(it) -> dict:
    return {(s["stat"], s.get("param")): s["value"] for s in it.stats}


@unittest.skipIf(NO_DATA, NO_DATA)
class OrmusRobes(unittest.TestCase):
    def uid(self) -> int:
        ids = [
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("index", "").strip() == "Ormus' Robes"
            and r.get("enabled", "").strip() == "1"
        ]
        if not ids:
            self.skipTest("no enabled Ormus' Robes row")
        return ids[0]

    def key(self, uid: int) -> str:
        rolls = forge.plan(TABLES, {"quality": "unique", "id": uid})["rolls"]
        k = [r["key"] for r in rolls if r["property"] == "sorc-skill-rand-ctc"]
        if not k:
            self.skipTest("Ormus' Robes rolls no sorc-skill-rand-ctc")
        return k[0]

    def test_installed_skills_give_the_s14_pairs(self):
        got = {
            sid: forge.sorc_random_skill_ctc(TABLES, sid, 12, 26)
            for sid in forge.SORC_RANDOM_SKILLS
        }
        self.assertEqual(got, ORMUS)

    def test_forge_and_read_back(self):
        from pd2save.items import parse_item

        uid = self.uid()
        k = self.key(uid)
        it, _ = forge.build(TABLES, {"quality": "unique", "id": uid, "rolls": {k: 10}})
        raw = it.to_bytes()
        back = parse_item(bytes(raw), 0, TABLES)[0]
        self.assertEqual(back.to_bytes(), raw)
        s = _stats(back)
        self.assertEqual(s[("item_singleskill", 53)], 2)
        self.assertEqual(s[("item_skilloncast", (53 << 6) | 23)], 12)

    def test_edit_perfects_numbers_and_keeps_the_skill(self):
        from pd2save import itemedit

        uid = self.uid()
        k = self.key(uid)
        low = {
            r["key"]: min(r["min"], r["max"])
            for r in forge.plan(TABLES, {"quality": "unique", "id": uid})["rolls"]
            if r["key"] != k and r["min"] != r["max"]
        }
        it, _ = forge.build(
            TABLES, {"quality": "unique", "id": uid, "rolls": {**low, k: 15}}
        )
        rolls = {
            r.key: r
            for r in itemedit.read_rolls(TABLES, itemedit.decode(it, TABLES)).rolls
        }
        self.assertEqual(rolls[k].value, 15)
        self.assertTrue(rolls[k].choice)
        self.assertTrue(rolls[k].editable)
        new = itemedit.build(TABLES, it, itemedit.plan(TABLES, it, {"perfect": True}))
        after = {
            r.key: r
            for r in itemedit.read_rolls(TABLES, itemedit.decode(new, TABLES)).rolls
        }
        self.assertEqual(after[k].value, 15)
        for key, r in after.items():
            if not r.choice and r.lo != r.hi:
                self.assertEqual(r.value, r.prop.perfect, key)
        s = _stats(new)
        self.assertEqual(s[("item_singleskill", 51)], 2)
        self.assertEqual(s[("item_skilloncast", (51 << 6) | 25)], 8)

    def test_changing_the_skill_moves_both_stats(self):
        from pd2save import itemedit

        uid = self.uid()
        k = self.key(uid)
        it, _ = forge.build(TABLES, {"quality": "unique", "id": uid, "rolls": {k: 10}})
        new = itemedit.build(TABLES, it, itemedit.plan(TABLES, it, {"rolls": {k: 6}}))
        s = _stats(new)
        self.assertEqual(s[("item_singleskill", 64)], 2)
        self.assertEqual(s[("item_skilloncast", (64 << 6) | 22)], 12)
        self.assertNotIn(("item_singleskill", 53), s)
        self.assertNotIn(("item_skilloncast", (53 << 6) | 23), s)

    def test_edit_item_offers_the_20_skills(self):
        from localedit import charview
        from pd2save import itemedit

        uid = self.uid()
        k = self.key(uid)
        it, _ = forge.build(TABLES, {"quality": "unique", "id": uid})
        dec = itemedit.decode(it, TABLES)
        rd = itemedit.read_rolls(TABLES, dec)
        view = next(
            e for e in itemedit.roll_view(TABLES, rd.rolls, dec, None) if e["key"] == k
        )
        self.assertTrue(view["choice"])
        self.assertIn("picks a skill", view["note"])
        opts = charview._choice_options(TABLES, view)
        self.assertEqual([o["value"] for o in opts], list(range(20)))
        self.assertEqual(
            (opts[0]["label"], opts[-1]["label"]), ("Ice Bolt", "Combustion")
        )

    def test_roll_quality_skips_the_pick(self):
        from pd2save import rollquality

        p = forge.Prop(TABLES, "sorc-skill-rand-ctc", "2", 12, 26, "u7", "Ormus' Robes")
        self.assertIsNone(rollquality.roll_range(p))

    def test_lookup_renders_every_property(self):
        from pd2save.gamedata import items as gi

        res = gi.item_lookup(TABLES, "Ormus' Robes", "unique", 1)["results"][0]
        self.assertEqual(res["name"], "Ormus' Robes")
        self.assertNotIn("unrendered", res)
        line = next(x for x in res["lines"] if "random Sorceress skill" in x)
        self.assertTrue(line.startswith("+2 to one random Sorceress skill"))
        self.assertIn("Frozen Orb (12% level 22)", line)
        self.assertIn("Combustion (8% level 23)", line)

    def test_a_skill_pick_is_not_a_chosen_number(self):
        from localedit.resolve import Ask, Resolver

        uid = self.uid()
        k = self.key(uid)
        rolls = forge.plan(TABLES, {"quality": "unique", "id": uid, "rolls": {k: 12}})[
            "rolls"
        ]
        r = object.__new__(Resolver)
        r.t = TABLES
        self.assertTrue(r._choice({"property": "sorc-skill-rand-ctc"}))
        fire = next(x["key"] for x in rolls if x["property"] == "extra-fire")
        self.assertEqual(
            r._chosen_rolls([{"stat": "fire", "value": 15}], rolls, "Ormus' Robes", {}),
            {fire: 15},
        )
        # "with 2 fire bolt" is no roll: it once set the pick to index 2 (Frost Nova)
        self.assertIsInstance(
            r._chosen_rolls(
                [{"stat": "fire bolt", "value": 2}], rolls, "Ormus' Robes", {}
            ),
            Ask,
        )


if __name__ == "__main__":
    unittest.main()
