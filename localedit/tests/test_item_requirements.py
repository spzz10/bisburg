"""Item requirements equal the game's check (D2Common 6FD76DB0 / 6FD76190 / 6FD511E0): a requirement
percent is applied with the truncating ratio (-25% of 125 is -31, so 94, not 93), the level
requirement counts the item's +single-skill and +non-class-skill Skills.txt reqlevel (+6 for a
non-class skill unless it is the wearer's class), and a magic, rare or crafted affix whose class is
the wearer's needs its classlevelreq, not its levelreq."""

from __future__ import annotations

import math
import unittest

from pd2save import forge, sheet
from pd2save import d2s
from pd2save.d2s import Character
from pd2save.items import FLAG_ETHEREAL, MODE_EQUIPPED, build_item
from pd2save.tables import CLASS_CODES

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import FIX, TABLES
except unittest.SkipTest as e:
    FIX, TABLES, NO_DATA = None, None, str(e)
else:
    NO_DATA = ""

WHO = "shteinburgstein"
AMAZON, PALADIN, BARBARIAN = (CLASS_CODES.index(c) for c in ("ama", "pal", "bar"))
SORCERESS, NECROMANCER = (CLASS_CODES.index(c) for c in ("sor", "nec"))
QUALITY = {"magic": 4, "rare": 6, "crafted": 8}


def _affix_id(suffix: bool, name: str, itype: str):
    """(saved id, row) of the named MagicPrefix/MagicSuffix row that rolls on `itype`, or (None, None)."""
    rows = TABLES.magic_suffixes if suffix else TABLES.magic_prefixes
    for idx in range(1, len(rows) + 1):
        row = TABLES.magic_affix(suffix, idx)
        if row and row.get("Name", "").strip() == name:
            if itype in (row.get(f"itype{i}", "").strip() for i in range(1, 8)):
                return idx, row
    return None, None


def _fillers(
    code: str, ilvl: int, quality: int, suffix: bool, n: int, groups: set, cap: int
) -> list:
    """Up to n affix ids that roll on the base, of no class, of groups not yet in `groups` (added to
    it), each needing at most level `cap`."""
    rows = TABLES.magic_suffixes if suffix else TABLES.magic_prefixes
    out = []
    for idx in range(1, len(rows) + 1):
        if len(out) == n:
            break
        row = TABLES.magic_affix(suffix, idx)
        if (
            not row
            or row.get("class", "").strip()
            or int(row.get("levelreq") or 0) > cap
        ):
            continue
        grp = row.get("group", "").strip()
        if grp and grp in groups:
            continue
        if forge.affix_ok(TABLES, suffix, idx, code, ilvl, quality) is None:
            groups.add(grp)
            out.append(idx)
    return out


def _trunc_pct(base: int, pct: int) -> int:
    """base plus pct% of it, the percent part truncated toward zero (the game's ratio)."""
    return base + math.trunc(base * pct / 100)


def _pct(it) -> int:
    return sum(s["value"] for s in it.stats if s["stat"] == "item_req_percent")


def _skill_reqs(it, stat: str) -> list[int]:
    return [
        int(TABLES.skills.get(s.get("param"), {}).get("reqlevel") or 0)
        for s in it.own_stats()
        if s["stat"] == stat
    ]


@unittest.skipIf(NO_DATA, NO_DATA)
class ItemRequirements(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        path = FIX / "saves_ok" / f"{WHO}.d2s"
        if not path.is_file():
            raise unittest.SkipTest(f"no {WHO} save")
        cls.ch = Character.parse(path.read_bytes(), TABLES)

    def worn(self, location: int, merc: bool = False):
        items = (
            (self.ch.merc_items.items if self.ch.merc_items else [])
            if merc
            else self.ch.items.items
        )
        for it in items:
            if it.mode == MODE_EQUIPPED and it.location == location:
                return it
        self.skipTest(f"nothing worn in location {location}")

    def forged(self, quality: str, index: str, **extra):
        rows = {"unique": TABLES.uniques, "set": TABLES.sets}[quality]
        ids = [i for i, r in enumerate(rows) if r.get("index") == index]
        if not ids:
            self.skipTest(f"no {quality} row {index}")
        try:
            return forge.build(TABLES, {"quality": quality, "id": ids[0], **extra})[0]
        except forge.ForgeError as e:
            self.skipTest(f"{index}: {e}")

    def assert_strength(self, it, want: int | None = None) -> int:
        d = TABLES.item(it.code)
        exp = _trunc_pct(d.reqstr, _pct(it))
        if it.flag(FLAG_ETHEREAL):
            exp -= 10
        self.assertEqual(it.requirements(TABLES).get("str"), exp)
        if want is not None:
            self.assertEqual(exp, want)
        return exp

    # -------------------------------------------------------------- strength rounding
    def test_fixture_gore_rider_and_templars_might(self):
        self.assert_strength(self.worn(9), 94)  # Gore Rider, -25%
        self.assert_strength(
            self.worn(3, merc=True), 198
        )  # the mercenary's Templar's Might, -15%

    def test_forged_set_items(self):
        self.assert_strength(self.forged("set", "Tal Rasha's Howling Wind"), 84)
        self.assert_strength(self.forged("set", "Trang-Oul's Girth"), 91)

    def test_positive_percent_unchanged(self):
        it = self.forged("unique", "The Humongous")
        d, pct = TABLES.item(it.code), _pct(it)
        self.assertGreater(pct, 0)
        self.assertEqual(self.assert_strength(it), d.reqstr + d.reqstr * pct // 100)

    def test_ethereal_is_truncated_minus_ten(self):
        it = self.forged("unique", "Gorerider", ethereal=True)
        self.assertTrue(it.flag(FLAG_ETHEREAL))
        self.assertEqual(
            self.assert_strength(it),
            _trunc_pct(TABLES.item(it.code).reqstr, _pct(it)) - 10,
        )

    # -------------------------------------------------------------- skill-based level
    def assert_single_skill_level(self, it) -> None:
        reqs = _skill_reqs(it, "item_singleskill")
        if not reqs:
            self.skipTest(f"{it.name(TABLES)} has no single-skill stat")
        self.assertGreaterEqual(it.requirements(TABLES)["level"], max(reqs))

    def test_single_skill_uniques(self):
        for index in ("Lazarus Spire", "Stormeye", "Rusthandle"):
            with self.subTest(index):
                self.assert_single_skill_level(self.forged("unique", index))

    def test_holy_thunder_runeword(self):
        ids = [
            i
            for i, r in enumerate(TABLES.runes)
            if r.get("Rune Name") == "Holy Thunder"
        ]
        if not ids:
            self.skipTest("no Holy Thunder row")
        try:
            it = forge.build(
                TABLES, {"quality": "runeword", "id": ids[0], "base": "wsp"}
            )[0]
        except forge.ForgeError as e:
            self.skipTest(f"Holy Thunder: {e}")
        self.assert_single_skill_level(it)

    def test_pluckeye_non_class_skill(self):
        it = self.forged("unique", "Pluckeye")
        reqs = _skill_reqs(it, "item_nonclassskill")
        if not reqs:
            self.skipTest("Pluckeye has no non-class skill stat")
        row = int(TABLES.uniques[it.unique_id].get("lvl req") or 0)
        self.assertEqual(it.requirements(TABLES)["level"], max(row, max(reqs) + 6))
        self.assertEqual(
            it.requirements(TABLES, PALADIN)["level"], max(row, max(reqs) + 6)
        )
        self.assertEqual(it.requirements(TABLES, AMAZON)["level"], max(row, max(reqs)))

    def test_swap_crystal_sword_by_class(self):
        it = self.worn(11)
        reqs = _skill_reqs(it, "item_nonclassskill")
        if not reqs:
            self.skipTest("the swap weapon has no non-class skill stat")
        self.assertEqual(
            it.requirements(TABLES, self.ch.class_id)["level"], max(reqs) + 6
        )  # 36
        self.assertEqual(it.requirements(TABLES, BARBARIAN)["level"], max(reqs))  # 30

    # -------------------------------------------------------------- class affixes' level
    def class_affix_item(
        self, quality: str, name: str, itype: str, code: str, slot: str
    ):
        """A forged `quality` `code` with the class suffix `name` (its row for `itype`) and other
        affixes of no class needing at most its classlevelreq, so that suffix sets the level."""
        sid, row = _affix_id(True, name, itype)
        if row is None:
            self.skipTest(f"no {name} row for {itype}")
        spec, ilvl = {"quality": quality, "base": code, "ilvl": 90, "automagic": 0}, 90
        if quality == "crafted":
            recipes = forge.craft_recipes(TABLES, code, False)
            if not recipes:
                self.skipTest(f"no crafting recipe takes {code}")
            spec = {"quality": quality, "base": code, "id": recipes[0]["id"]}
            ilvl = recipes[0]["max_ilvl"]
        q, groups = QUALITY[quality], {row.get("group", "").strip()}
        cap = int(row.get("classlevelreq") or 0)
        pres, sufs = {"magic": (1, 0), "rare": (3, 2), "crafted": (2, 1)}[quality]
        spec["prefixes"] = _fillers(code, ilvl, q, False, pres, groups, cap)
        spec["suffixes"] = [sid] + _fillers(code, ilvl, q, True, sufs, groups, cap)
        try:
            it = forge.build(TABLES, spec)[0]
        except forge.ForgeError as e:
            self.skipTest(f"{quality} {name}: {e}")
        self.assertEqual(it.quality, q)
        return it, row, sheet.Worn(it, slot, it.name(TABLES))

    def assert_class_level(self, it, row, w, own: int, other: int) -> None:
        """classlevelreq for `own`, levelreq for `other` and for no class (a mercenary, the shared
        stash); the worn-gear check passes for `own` at classlevelreq, and not for `other`."""
        low, high = int(row["classlevelreq"]), int(row["levelreq"])
        self.assertLess(low, high)
        self.assertEqual(it.requirements(TABLES, own)["level"], low)
        self.assertEqual(it.requirements(TABLES, other)["level"], high)
        self.assertEqual(it.requirements(TABLES)["level"], high)
        for cls, want in ((own, ""), (other, f"needs level {high} (has {low})")):
            ctx = sheet.Ctx(
                TABLES,
                level=low,
                class_id=cls,
                base={("strength", 0): 500, ("dexterity", 0): 500},
            )
            self.assertEqual(sheet._reqs_ok(TABLES, ctx, w, [w]), want)

    def test_teleportation_amulet_by_class(self):
        for quality in QUALITY:  # of Teleportation: levelreq 48, Sorceress 18
            with self.subTest(quality):
                it, row, w = self.class_affix_item(
                    quality, "of Teleportation", "amul", "amu", "neck"
                )
                self.assert_class_level(it, row, w, SORCERESS, PALADIN)

    def test_lower_resistance_staff_by_class(self):
        for quality in QUALITY:  # of Lower Resistance: levelreq 72, Necromancer 30
            with self.subTest(quality):
                it, row, w = self.class_affix_item(
                    quality, "of Lower Resistance", "staf", "cst", "right hand"
                )
                self.assert_class_level(it, row, w, NECROMANCER, SORCERESS)

    # -------------------------------------------------------------- the worn-gear check
    def test_reqs_ok_one_point_under(self):
        boots = self.worn(9)
        need = self.assert_strength(boots, 94)
        ctx = sheet.Ctx(
            TABLES,
            level=self.ch.level,
            class_id=self.ch.class_id,
            base={("strength", 0): need - 1, ("dexterity", 0): 500},
        )
        w = sheet.Worn(boots, "feet", boots.name(TABLES))
        self.assertIn(f"needs strength {need}", sheet._reqs_ok(TABLES, ctx, w, [w]))
        ctx = sheet.Ctx(
            TABLES,
            level=self.ch.level,
            class_id=self.ch.class_id,
            base={("strength", 0): need, ("dexterity", 0): 500},
        )
        self.assertEqual(sheet._reqs_ok(TABLES, ctx, w, [w]), "")

    def test_worn_edit_problem_uses_the_characters_class(self):
        """An Amazon at level 10 without the Dexterity for a Short Bow edits it into Pluckeye: the bow was
        already kept off by Dexterity, and Pluckeye's Amazon level (7, not 12) is no new problem."""
        path = FIX / "saves_ok" / "eeeee.d2s"
        if not path.is_file():
            self.skipTest("no eeeee save")
        ch = Character.parse(path.read_bytes(), TABLES)
        ch.prefix[d2s.OFF_CLASS] = AMAZON
        ch.set_level(10, grant_points=False)
        ch.set_stat("dexterity", 10)
        pluck = self.forged("unique", "Pluckeye")
        if (
            not _skill_reqs(pluck, "item_nonclassskill")
            or pluck.requirements(TABLES, AMAZON)["level"] > 10
        ):
            self.skipTest("Pluckeye's tables do not give this case")
        self.assertGreater(pluck.requirements(TABLES)["level"], 10)  # the non-player +6
        bow = build_item(TABLES, pluck.code)
        for it in (bow, pluck):
            it.set_position(MODE_EQUIPPED, 4, 0, 0, 0)  # the right hand
        rest = [
            it
            for it in ch.items.items
            if it.mode != MODE_EQUIPPED and not TABLES.is_type(it.code, "char")
        ]
        self.assertIsNone(
            sheet.worn_edit_problem(ch, TABLES, rest + [bow], rest + [pluck], len(rest))
        )


if __name__ == "__main__":
    unittest.main()
