"""The damage of a low-quality weapon (a new character's Short Sword or Hand Axe): the game gives it 3/4 of the
base's damage, rounded down and at least 1, so a low-quality Hand Axe is 2-4 and not the normal one's 3-6."""

from __future__ import annotations

import unittest
from dataclasses import replace

from pd2save import sheet
from pd2save.d2s import Character
from pd2save.items import FLAG_ETHEREAL, build_item

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, FIX, TABLES
except unittest.SkipTest as e:
    EEEEE, FIX, TABLES, NO_DATA = None, None, None, str(e)
else:
    NO_DATA = ""

SHEET_KEYS = {"one": "one_handed", "two": "two_handed", "throw": "throw"}


def _character(path) -> Character:
    return Character.parse(path.read_bytes(), TABLES)


def _weapon(ch: Character, code: str):
    return next(i for i in ch.items.items if i.code.strip() == code)


def _low(code: str, **stats):
    it = replace(build_item(TABLES, code), quality=1)
    it.stats = [{"id": 0, "stat": k, "value": v} for k, v in stats.items()]
    return it


def _own(it) -> dict:
    return sheet.weapon_damage(TABLES, sheet.Worn(it, "right hand", it.code.strip()))


@unittest.skipIf(NO_DATA, NO_DATA)
class InferiorWeaponDamage(unittest.TestCase):
    def assert_damage(self, it, want: dict) -> None:
        """The tooltip header and the character sheet both give `want`."""
        self.assertEqual(it.describe(TABLES, rolls=False)["damage"], want)
        own = _own(it)
        self.assertEqual({k: own[v] for k, v in SHEET_KEYS.items() if v in own}, want)

    def test_the_short_sword_of_a_game_save(self):
        sword = _weapon(_character(EEEEE), "ssd")
        self.assertEqual(sword.quality, 1)
        self.assertEqual(sword.describe(TABLES)["damage"], {"one": [1, 5]})
        own = _own(sword)
        self.assertEqual(own["base"]["one_handed"], [1, 5])
        self.assertEqual(own["one_handed"], [1, 5])

    def test_the_hand_axe_of_a_new_character(self):
        path = FIX / "saves_game_s14_v105" / "freshseason.d2s"
        axe = _weapon(_character(path), "hax")
        self.assertEqual(axe.quality, 1)
        self.assert_damage(axe, {"one": [2, 4]})
        self.assert_damage(replace(axe, quality=2), {"one": [3, 6]})

    def test_normal_and_superior_keep_the_full_base(self):
        sword = _weapon(_character(EEEEE), "ssd")
        for quality in (2, 3):
            with self.subTest(quality=quality):
                self.assert_damage(replace(sword, quality=quality), {"one": [2, 7]})

    def test_every_way_of_using_a_weapon_and_the_floor_of_one(self):
        for code, want in (
            ("clb", {"one": [1, 4]}),
            ("sst", {"two": [1, 3]}),
            ("jav", {"one": [1, 3], "throw": [4, 7]}),
            ("wnd", {"one": [1, 3]}),
            ("ktr", {"one": [3, 6]}),
        ):
            with self.subTest(code=code):
                self.assert_damage(_low(code), want)

    def test_enhanced_and_flat_damage_go_on_the_reduced_base(self):
        axe = _low(
            "hax", item_mindamage_percent=50, item_maxdamage_percent=50, mindamage=1
        )
        self.assert_damage(axe, {"one": [4, 6]})

    def test_ethereal_is_applied_after_the_reduction(self):
        katar = _low("ktr")
        katar.flags |= 1 << FLAG_ETHEREAL
        self.assert_damage(katar, {"one": [3, 7]})  # 5-8 -> 3-6 -> 3-7

    def test_the_damage_calculator_starts_from_the_reduced_base(self):
        ch = _character(EEEEE)
        self.assertEqual(_weapon(ch, "ssd").quality, 1)
        out = sheet.compute(ch, TABLES)
        self.assertEqual(out["weapon"]["base_damage"], [1, 5])
        parts = out["damage_per_hit"]["attack"]["base"]
        weapon = [p for p in parts if ": base " in p["from"]]
        self.assertEqual([p["value"] for p in weapon], ["1-5"])
        self.assertTrue(weapon[0]["from"].endswith(": base 1-5 (low quality)"))


if __name__ == "__main__":
    unittest.main()
