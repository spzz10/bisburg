"""A rolled value func 17 saves as its stat stops at that stat's save width: Baranar's Star (dmg-cold 50-300)
and the Winter runeword (200-320) save their cold length in 8 bits, so their roll range ends at 255 and both
can be forged and made perfect. The cold damage itself keeps the row's min and max."""

from __future__ import annotations

import unittest

from pd2save import forge, itemedit

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES
except unittest.SkipTest as e:
    TABLES, NO_DATA = None, str(e)
else:
    NO_DATA = ""


def _stats(it) -> dict:
    return {s["stat"]: s["value"] for s in it.stats}


@unittest.skipIf(NO_DATA, NO_DATA)
class RollSaveWidth(unittest.TestCase):
    def baranar(self) -> int:
        ids = [
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("index", "").strip() == "Baranar's Star"
            and r.get("enabled", "").strip() == "1"
        ]
        if not ids:
            self.skipTest("no enabled Baranar's Star row")
        return ids[0]

    def keys(self, uid: int) -> tuple[str, str]:
        """Roll keys of Baranar's Star's cold damage and enhanced damage."""
        rolls = forge.plan(TABLES, {"quality": "unique", "id": uid})["rolls"]
        by = {r["property"]: r["key"] for r in rolls}
        if "dmg-cold" not in by or "dmg%" not in by:
            self.skipTest("Baranar's Star rolls no dmg-cold or dmg%")
        return by["dmg-cold"], by["dmg%"]

    def test_baranar_builds_with_cold_length_255(self):
        uid = self.baranar()
        cold, _ = self.keys(uid)
        it, _ = forge.build(TABLES, {"quality": "unique", "id": uid})
        s = _stats(it)
        self.assertEqual(
            (s["coldmindam"], s["coldmaxdam"], s["coldlength"]), (50, 300, 255)
        )
        roll = next(
            r
            for r in forge.plan(TABLES, {"quality": "unique", "id": uid})["rolls"]
            if r["key"] == cold
        )
        self.assertEqual(
            (roll["min"], roll["max"], roll["value"], roll["perfect"]),
            (50, 255, 255, True),
        )

    def test_roll_above_the_save_width_is_outside_the_range(self):
        uid = self.baranar()
        cold, _ = self.keys(uid)
        it, _ = forge.build(
            TABLES, {"quality": "unique", "id": uid, "rolls": {cold: 255}}
        )
        self.assertEqual(_stats(it)["coldlength"], 255)
        with self.assertRaises(forge.ForgeError) as e:
            forge.build(TABLES, {"quality": "unique", "id": uid, "rolls": {cold: 256}})
        self.assertIn("outside its range 50-255", str(e.exception))
        self.assertNotIn("save width", str(e.exception))

    def test_edit_perfect_reaches_255(self):
        uid = self.baranar()
        cold, ed = self.keys(uid)
        it, _ = forge.build(
            TABLES, {"quality": "unique", "id": uid, "rolls": {cold: 60, ed: 210}}
        )
        self.assertEqual(_stats(it)["coldlength"], 60)
        new = itemedit.build(TABLES, it, itemedit.plan(TABLES, it, {"perfect": True}))
        s = _stats(new)
        self.assertEqual(s["coldlength"], 255)
        self.assertEqual(
            (s["item_maxdamage_percent"], s["item_mindamage_percent"]), (250, 250)
        )

    def test_winter_runeword_builds(self):
        ids = [
            i
            for i, r in enumerate(TABLES.runes)
            if r.get("Rune Name", "").strip() == "Winter"
            and r.get("complete", "").strip() == "1"
        ]
        if not ids:
            self.skipTest("no complete Winter row")
        row = TABLES.runes[ids[0]]
        bases = [
            c
            for c, d in TABLES.items.items()
            if d.gemsockets >= 4
            and forge.forgeable_base(TABLES, c)
            and forge.runeword_bases_ok(TABLES, row, c)
        ]
        if not bases:
            self.skipTest("no 4-socket base the Winter row allows")
        it, _ = forge.build(
            TABLES, {"quality": "runeword", "id": ids[0], "base": bases[0]}
        )
        self.assertEqual(_stats(it)["coldlength"], 255)

    def test_func_17_with_a_par_keeps_its_range(self):
        p = forge.Prop(TABLES, "dmg-cold", "75", 10, 400, "x1", "test")
        self.assertEqual((p.lo, p.hi), (10, 400))


if __name__ == "__main__":
    unittest.main()
