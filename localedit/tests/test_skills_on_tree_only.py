"""PD2 keeps some class skills off the skill tree (the Barbarian's old weapon masteries). "Every skill" and
skill names in the chat reach only the tree's skills; setting every skill to 0 still clears the hidden ones.
The off-tree ids come from the tables' skill tree, not from names (the trimmed tables have no string.tbl)."""

from __future__ import annotations

import shutil
import unittest

try:
    from localedit.tests.support import FIX, TABLES, Sandbox
except unittest.SkipTest as e:
    FIX, TABLES, Sandbox, NO_DATA = None, None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

BARBARIAN, SORCERESS = 4, 1


def off_tree(class_id: int) -> list[int]:
    tree = TABLES.skill_tree(class_id)["skills"]
    return [sid for sid, _ in TABLES.class_skills(class_id) if not tree[sid]["page"]]


def on_tree(class_id: int) -> list[int]:
    tree = TABLES.skill_tree(class_id)["skills"]
    return [sid for sid, _ in TABLES.class_skills(class_id) if tree[sid]["page"]]


@unittest.skipIf(NO_DATA, NO_DATA)
class SkillsOnTreeOnly(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        barb = FIX / "saves_game_s14_v105" / "HensenJuang.d2s"
        shutil.copy(barb, self.save / barb.name)
        self.barb = barb.stem
        self.assertEqual(self.char(self.barb).class_id, BARBARIAN)
        self.off = off_tree(BARBARIAN)
        self.assertTrue(self.off, "the Barbarian has skills off the tree")

    def points(self, name: str) -> dict[int, int]:
        return {s["id"]: s["points"] for s in self.char(name).skills_view()}

    def test_every_skill_leaves_the_off_tree_slots(self):
        self.mgr.run("set_skills", {"name": self.barb, "skills": {str(self.off[0]): 3}})
        before = self.points(self.barb)
        self.mgr.run("set_skills", {"name": self.barb, "all_to": 20})
        after = self.points(self.barb)
        self.assertEqual(
            {s: after[s] for s in self.off}, {s: before[s] for s in self.off}
        )
        self.assertEqual(after[self.off[0]], 3)
        self.assertEqual({after[s] for s in on_tree(BARBARIAN)}, {20})

    def test_every_skill_to_zero_clears_the_off_tree_slots(self):
        self.mgr.run("set_skills", {"name": self.barb, "skills": {str(self.off[0]): 5}})
        self.assertEqual(self.points(self.barb)[self.off[0]], 5)
        self.mgr.run("set_skills", {"name": self.barb, "all_to": 0})
        self.assertEqual(set(self.points(self.barb).values()), {0})

    def test_names_match_only_the_tree(self):
        from localedit.catalog import Catalog

        cat = Catalog(TABLES)
        names = dict(TABLES.class_skills(BARBARIAN))
        for sid in self.off:
            hit = cat.skill(names[sid], BARBARIAN)
            ids = [h[0] for h in hit] if isinstance(hit, list) else [hit and hit[0]]
            self.assertNotIn(sid, ids, names[sid])
        for sid in on_tree(BARBARIAN):
            hit = cat.skill(names[sid], BARBARIAN)
            self.assertIsInstance(hit, tuple, names[sid])
            self.assertEqual(hit[0], sid, names[sid])

    def test_add_to_every_skill_skips_the_off_tree_slots(self):
        from localedit.resolve import Resolver

        res = Resolver(self.mgr).resolve(
            [{"do": "skills", "all_to": 5, "add": True}], self.barb
        )
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual([s.op for s in res.steps], ["set_skills"])
        keys = {int(k) for k in res.steps[0].args["skills"]}
        self.assertTrue(keys)
        self.assertFalse(keys & set(self.off))

    def test_a_class_all_on_the_tree_sets_every_slot(self):
        sorc = "Phasinghydravid"
        self.assertEqual(self.char(sorc).class_id, SORCERESS)
        self.assertEqual(off_tree(SORCERESS), [])
        self.mgr.run("set_skills", {"name": sorc, "all_to": 20})
        pts = self.points(sorc)
        self.assertEqual(len(pts), 33)
        self.assertEqual(set(pts.values()), {20})


if __name__ == "__main__":
    unittest.main()
