"""Perfect rolls with a base upgrade in the same item edit also perfect the upgraded base's defense: the new
base's top (maxac), not the place the cube keeps (D524.1), which `upgrade` alone still gives. An explicit
`rolls.def` still wins, an ethereal item saves the top x 1.25, and an enhanced-defense armour the cube maps
above the new range keeps that value (no roll, D595.1). Min-max's merged {upgrade, perfect} step does the same,
so its next plan has no def-only step left for the items it just upgraded."""

from __future__ import annotations

import unittest

from pd2save import forge, itemedit
from pd2save.d2s import Character
from pd2save.items import ethereal_defense
from pd2save.ops import item_keys

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import FIX, TABLES, Sandbox
except unittest.SkipTest as e:
    FIX, TABLES, Sandbox, NO_DATA = None, None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "shteinburgstein"


def _unique(name: str) -> int:
    return next(i for i, r in enumerate(TABLES.uniques) if r.get("index") == name)


@unittest.skipIf(NO_DATA, NO_DATA)
class UpgradePerfectDefense(Sandbox):
    def shaftstop(self):
        """The fixture's Shaftstop (Mesh Armor), its only upgrade (Boneweave) and that base's row."""
        ch = Character.parse((FIX / "saves_ok" / f"{WHO}.d2s").read_bytes(), TABLES)
        it = next(i for i in ch.items.items if i.code.strip() == "xhn")
        up = itemedit.plan(TABLES, it, {}).options["upgrades"][0]["base"]
        return it, up, TABLES.item(up)

    def defense(self, changes: dict) -> tuple[int, int | None]:
        it, up, _ = self.shaftstop()
        p = itemedit.plan(TABLES, it, {"upgrade": up, **changes})
        return p.dec.defense, p.changes.get("rolls", {}).get("def")

    def test_perfect_true_gives_the_new_base_its_top_defense(self):
        _, _, b = self.shaftstop()
        self.assertEqual(self.defense({"perfect": True}), (b.maxac, b.maxac))

    def test_upgrade_alone_keeps_the_mapped_place(self):
        _, _, b = self.shaftstop()
        d, roll = self.defense({})
        self.assertEqual(d, roll)
        self.assertLess(d, b.maxac)
        self.assertGreaterEqual(d, b.minac)

    def test_perfect_naming_def_gives_the_top(self):
        _, _, b = self.shaftstop()
        self.assertEqual(self.defense({"perfect": ["def"]}), (b.maxac, b.maxac))

    def test_an_explicit_def_roll_wins_over_perfect(self):
        _, _, b = self.shaftstop()
        lo = b.minac + 1
        self.assertEqual(
            self.defense({"perfect": True, "rolls": {"def": lo}}), (lo, lo)
        )

    def test_ethereal_saves_the_top_times_one_and_a_quarter(self):
        out = self.mgr.run(
            "forge_item",
            {
                "owner": self.name,
                "spec": {
                    "quality": "unique",
                    "id": _unique("Skin of the Vipermagi"),
                    "ethereal": True,
                },
                "where": "stash",
            },
        )
        key = out["added"]
        up = self.mgr.run("item_edit_preview", {"owner": self.name, "key": key})[
            "options"
        ]["upgrades"][0]["base"]
        self.mgr.run(
            "item_edit",
            {
                "owner": self.name,
                "key": key,
                "changes": {"upgrade": up, "perfect": True},
            },
        )
        it = next(i for i in self.char().items.items if i.code.strip() == up)
        self.assertEqual(it.defense, ethereal_defense(TABLES.item(up).maxac))

    def test_an_enhanced_defense_armour_above_the_new_range_keeps_its_mapped_value(
        self,
    ):
        # a forged Shaftstop's enhanced defense saves the base's maxac + 1, which the cube maps above the new range
        it, _ = forge.build(
            TABLES, {"quality": "unique", "id": _unique("Shaftstop"), "ethereal": True}
        )
        up = itemedit.plan(TABLES, it, {}).options["upgrades"][0]["base"]
        plain = itemedit.plan(TABLES, it, {"upgrade": up})
        perfect = itemedit.plan(TABLES, it, {"upgrade": up, "perfect": True})
        self.assertGreater(plain.dec.defense, ethereal_defense(TABLES.item(up).maxac))
        self.assertEqual(perfect.dec.defense, plain.dec.defense)
        self.assertNotIn("def", perfect.changes.get("rolls", {}))

    def test_minmax_upgrades_reach_the_top_and_leave_no_def_only_step(self):
        args = {"name": WHO, "merc": True, "goal": "mapping"}
        steps = self.mgr.run("minmax_plan", args)["apply"]["args"]["steps"]
        upgraded = {
            st["changes"]["upgrade"] for st in steps if "upgrade" in st["changes"]
        }
        self.assertTrue(upgraded)
        for st in steps:
            ch = st["changes"]
            if "upgrade" in ch and "def" in ch.get("rolls", {}):
                self.assertEqual(
                    ch["rolls"]["def"], TABLES.item(ch["upgrade"]).maxac, st
                )

        self.mgr.run("minmax_apply", {"name": WHO, "steps": steps})
        ch = self.char(WHO)
        fresh = {
            k
            for own in (ch.items.items, ch.merc_items.items if ch.merc_items else [])
            for k, it in zip(item_keys(own), own)
            if it.code.strip() in upgraded
        }
        self.assertTrue(fresh)
        for st in self.mgr.run("minmax_plan", args)["apply"]["args"]["steps"]:
            c = st["changes"]
            if st["key"] in fresh:
                self.assertFalse(set(c) == {"rolls"} and set(c["rolls"]) == {"def"}, st)


if __name__ == "__main__":
    unittest.main()
