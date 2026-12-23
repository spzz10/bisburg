"""Perfect rolls with a base upgrade in the same item edit also perfect the upgraded base's defense: the new
base's top (maxac), not the place the cube keeps (D524.1), which `upgrade` alone still gives. An explicit
`rolls.def` still wins, an ethereal item saves the top x 1.25, and an enhanced-defense armour the cube maps
above the new range keeps that value (no roll, D595.1). An {upgrade, perfect} step applied through minmax_apply
does the same, so the next plan has no def-only step left for the items it just upgraded. The Character tab's
editor gets each upgrade's defense roll (charview.item_options), also for a fixed-defense belt, so All perfect
sends its top."""

from __future__ import annotations

import unittest

from localedit import charview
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

    def upgrade_roll(self, owner: str, key: str, up: str) -> dict | None:
        """The Character tab editor's defense roll for one upgrade of the item (charview.item_options)."""
        o = charview.item_options(self.mgr, owner, key)
        return next(u for u in o["upgrades"] if u["base"] == up)["defense_roll"]

    def upgraded(self, owner: str, key: str, up: str, rolls: dict):
        self.mgr.run(
            "item_edit",
            {
                "owner": owner,
                "key": key,
                "changes": {"upgrade": up, "rolls": rolls},
            },
        )
        return next(i for i in self.char(owner).items.items if i.code.strip() == up)

    def test_the_editor_offers_the_upgraded_bases_defense_roll(self):
        it, up, b = self.shaftstop()
        own = self.char(WHO).items.items
        key = next(k for k, x in zip(item_keys(own), own) if x.code.strip() == "xhn")
        dr = self.upgrade_roll(WHO, key, up)
        mapped = itemedit.plan(TABLES, it, {"upgrade": up}).changes["rolls"]["def"]
        self.assertEqual(
            (dr["key"], dr["min"], dr["max"], dr["value"], dr["perfect_value"]),
            ("def", b.minac, b.maxac, mapped, b.maxac),
        )
        self.assertLess(dr["value"], dr["perfect_value"])
        # All perfect in the editor sends that top with the upgrade
        self.assertEqual(
            self.upgraded(WHO, key, up, {"def": dr["perfect_value"]}).defense, b.maxac
        )

    def test_a_fixed_defense_belt_gets_the_new_bases_defense_roll(self):
        key = self.mgr.run(
            "forge_item",
            {
                "owner": self.name,
                "spec": {"quality": "unique", "id": _unique("Nightsmoke")},
                "where": "stash",
            },
        )["added"]
        o = charview.item_options(self.mgr, self.name, key)
        self.assertNotIn("def", [r["key"] for r in o["rolls"]])
        up = next(u["base"] for u in o["upgrades"] if u["name"] == "Mesh Belt")
        b = TABLES.item(up)
        self.assertLess(b.minac, b.maxac)
        dr = self.upgrade_roll(self.name, key, up)
        ch = self.char()
        it = next(
            x for k, x in zip(item_keys(ch.items.items), ch.items.items) if k == key
        )
        mapped = itemedit.plan(TABLES, it, {"upgrade": up}).changes["rolls"]["def"]
        self.assertEqual(
            (dr["min"], dr["max"], dr["value"], dr["perfect_value"]),
            (b.minac, b.maxac, mapped, b.maxac),
        )
        lo = self.upgraded(self.name, key, up, {"def": b.minac}).defense
        self.assertEqual(lo, b.minac)

    def test_no_defense_roll_for_an_enhanced_defense_armour_above_the_new_range(self):
        key = self.mgr.run(
            "forge_item",
            {
                "owner": self.name,
                "spec": {
                    "quality": "unique",
                    "id": _unique("Shaftstop"),
                    "ethereal": True,
                },
                "where": "stash",
            },
        )["added"]
        o = charview.item_options(self.mgr, self.name, key)
        self.assertTrue(o["upgrades"])
        self.assertIsNone(o["upgrades"][0]["defense_roll"])

    def upgrade_merc_bases(self, changes: dict) -> tuple[dict, list[dict]]:
        """Every mercenary base upgrade Min-max offers, applied through minmax_apply with `changes` added to
        each step: the upgraded mercenary items by their new key, then the next mapping plan's steps."""
        opts = self.mgr.run(
            "minmax_options", {"name": WHO, "kinds": ["base"], "merc": True}
        )
        ups = [
            (it["key"], it["options"]["base"][0]["base_code"])
            for it in opts["items"]
            if it.get("merc") and it["options"].get("base")
        ]
        self.assertTrue(ups)
        steps = [
            {"key": k, "changes": {"upgrade": code, **changes}, "merc": True}
            for k, code in ups
        ]
        res = self.mgr.run("minmax_apply", {"name": WHO, "steps": steps})
        merc = self.char(WHO).merc_items.items
        upgraded = {
            k: it
            for k, it in zip(item_keys(merc), merc)
            if k in {e["key"] for e in res["edited"]}
        }
        self.assertEqual(
            sorted(it.code.strip() for it in upgraded.values()),
            sorted(code for _, code in ups),
        )
        plan = self.mgr.run(
            "minmax_plan", {"name": WHO, "merc": True, "goal": "mapping"}
        )
        return upgraded, plan["apply"]["args"]["steps"]

    def test_minmax_upgrades_reach_the_top_and_leave_no_def_only_step(self):
        upgraded, steps = self.upgrade_merc_bases({"perfect": True})
        for it in upgraded.values():
            self.assertEqual(it.defense, TABLES.item(it.code.strip()).maxac, it.code)
        self.assertEqual([st for st in steps if st["key"] in upgraded], [])

    def test_minmax_upgrades_alone_leave_a_def_step_to_the_top(self):
        upgraded, steps = self.upgrade_merc_bases({})
        self.assertEqual(
            sorted(
                (st["key"], st["changes"].get("rolls", {}).get("def"))
                for st in steps
                if st["key"] in upgraded
            ),
            sorted(
                (k, TABLES.item(it.code.strip()).maxac) for k, it in upgraded.items()
            ),
        )


if __name__ == "__main__":
    unittest.main()
