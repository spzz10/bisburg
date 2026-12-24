"""The PD2 armory lists every Barbarian skill but Split Throw (375). Its points are what the level gives less
the listed and unspent points, so an import puts them back there instead of losing them; with two unlisted
skills it cannot tell which holds them and adds them to spend. Synthetic armory data only."""

from __future__ import annotations

import unittest

from pd2save import tooltip

try:
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

BARBARIAN, SPLIT_THROW, DEEP_WOUNDS = 4, 375, 368
NOTE = "The PD2 armory does not list "


def armory(levels: dict[int, int] | None, unspent: int = 0) -> dict:
    """A level 99 Barbarian whose armory lists `levels` (id -> points); None: no skill list at all."""
    ch = {
        "name": "Testbarb",
        "class": {"id": BARBARIAN, "name": "Barbarian"},
        "level": 99,
        "attributes": {"strength": 30, "dexterity": 20, "vitality": 25, "energy": 10},
        "points": {"stat": 0, "skill": unspent},
    }
    if levels is not None:
        ch["skills"] = [{"id": sid, "level": lv} for sid, lv in levels.items()]
    return {"character": ch, "items": []}


def listed(total: int, with_deep_wounds: bool = True) -> dict[int, int]:
    """Ids 126-155 (and 368) at 0, with `total` points spread 20 at a time from the first."""
    ids = list(range(126, 156)) + ([DEEP_WOUNDS] if with_deep_wounds else [])
    out = dict.fromkeys(ids, 0)
    for sid in (130, 140, 150, 145, 135, 155):
        out[sid] = min(total, 20)
        total -= out[sid]
    assert total == 0
    return out


@unittest.skipIf(NO_DATA, NO_DATA)
class UnlistedSkill(Sandbox):
    def build(self, data: dict, difficulty: str = "normal"):
        ch, report, _name = self.mgr._armory_build(data, None, difficulty)
        return ch, report

    def points(self, ch, sid: int) -> int:
        ids = [s for s, _ in TABLES.class_skills(BARBARIAN)]
        return ch.skills[ids.index(sid)]

    def notes(self, report: dict) -> list[str]:
        return [n for n in report["notes"] if n.startswith(NOTE)]

    def test_normal_puts_the_missing_points_in_the_unlisted_skill(self):
        ch, report = self.build(armory(listed(90)))
        self.assertEqual(self.points(ch, SPLIT_THROW), 8)
        self.assertEqual(ch.get_stat("newskills"), 0)
        self.assertEqual(sum(ch.skills) + ch.get_stat("newskills"), 98)
        self.assertEqual(self.points(ch, 130), 20)  # a listed skill keeps its points
        self.assertEqual(len(self.notes(report)), 1, report["notes"])

    def test_done_adds_the_quest_points_once(self):
        ch, report = self.build(armory(listed(90)), "done")
        self.assertEqual(self.points(ch, SPLIT_THROW), 8)
        self.assertEqual(ch.get_stat("newskills"), 12)
        self.assertEqual(sum(ch.skills) + ch.get_stat("newskills"), 110)
        got = self.notes(report)
        self.assertEqual(len(got), 1, report["notes"])
        self.assertIn(tooltip.clean(TABLES.skill_name(SPLIT_THROW)).strip(), got[0])
        self.assertIn(" 8 ", got[0])

    def test_nothing_missing_changes_nothing(self):
        for total, unspent in ((98, 0), (90, 8), (98, 3)):
            ch, report = self.build(armory(listed(total), unspent))
            self.assertEqual(self.points(ch, SPLIT_THROW), 0, total)
            self.assertEqual(ch.get_stat("newskills"), unspent)
            self.assertEqual(self.notes(report), [])

    def test_no_skill_list_changes_nothing(self):
        ch, report = self.build(armory(None))
        self.assertEqual(sum(ch.skills), 0)
        self.assertEqual(ch.get_stat("newskills"), 0)
        self.assertEqual(self.notes(report), [])

    def test_two_unlisted_skills_add_the_points_to_spend(self):
        ch, report = self.build(armory(listed(70, with_deep_wounds=False)))
        self.assertEqual(self.points(ch, SPLIT_THROW), 0)
        self.assertEqual(self.points(ch, DEEP_WOUNDS), 0)
        self.assertEqual(ch.get_stat("newskills"), 28)
        self.assertEqual(len(self.notes(report)), 1, report["notes"])

    def test_more_than_the_skill_holds_goes_to_spend(self):
        ch, _report = self.build(armory(listed(73)))  # 25 missing, Split Throw holds 20
        self.assertEqual(self.points(ch, SPLIT_THROW), 20)
        self.assertEqual(ch.get_stat("newskills"), 5)

    def test_same_input_same_bytes(self):
        data = armory(listed(90))
        self.assertEqual(self.build(data)[0].to_bytes(), self.build(data)[0].to_bytes())


if __name__ == "__main__":
    unittest.main()
