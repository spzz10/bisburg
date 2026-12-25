"""Add-item search and the magic, rare or crafted builder list each plain base once: non-droppable
weapon/armor twin bases (`7cr2`, `rar`, `rbe`) are filtered out while droppable bases, Wirt's Leg,
uniques on those bases and tables without a `spawnable` column are unaffected."""

from __future__ import annotations

import unittest

from localedit import app as appmod
from localedit import charview
from pd2save.tables import ItemDef, Tables

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests import support
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    support = None
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""


@unittest.skipIf(NO_DATA, NO_DATA)
class HiddenTwinHelper(unittest.TestCase):
    def test_twins_and_non_twins(self):
        for code in ("7cr2", "rar", "rbe"):
            self.assertTrue(charview.hidden_twin(TABLES, code), code)
        for code in ("7cr", "uhn", "utc", "leg", "r30", "box"):
            self.assertFalse(charview.hidden_twin(TABLES, code), code)

    def test_table_without_spawnable_column_filters_nothing(self):
        t = Tables(
            items={
                "7cr": ItemDef(
                    code="7cr",
                    name="Phase Blade",
                    kind="weapon",
                    type="swor",
                    type2="",
                    width=2,
                    height=3,
                    stackable=False,
                    maxstack=0,
                    compactsave=False,
                    minac=0,
                    maxac=0,
                    durability=0,
                    nodurability=True,
                    gemsockets=6,
                    namestr="7cr",
                    levelreq=54,
                ),
                "7cr2": ItemDef(
                    code="7cr2",
                    name="2H Phase Blade",
                    kind="weapon",
                    type="swor",
                    type2="",
                    width=2,
                    height=3,
                    stackable=False,
                    maxstack=0,
                    compactsave=False,
                    minac=0,
                    maxac=0,
                    durability=0,
                    nodurability=True,
                    gemsockets=6,
                    namestr="7cr",
                    levelreq=54,
                ),
            },
            _extra={
                ("Weapons.txt", False): [
                    {"code": "7cr", "name": "Phase Blade"},
                    {"code": "7cr2", "name": "2H Phase Blade"},
                ]
            },
        )
        self.assertFalse(charview.hidden_twin(t, "7cr2"))
        self.assertFalse(charview.hidden_twin(t, "7cr"))


@unittest.skipIf(NO_DATA, NO_DATA)
class HiddenTwinLists(Sandbox):
    def test_build_bases_drops_hidden_twins(self):
        for quality in ("magic", "rare", "crafted"):
            pb_codes = [
                b["code"]
                for b in charview.build_bases(self.mgr, support.base("7cr"), quality)
            ]
            self.assertIn("7cr", pb_codes, quality)
            self.assertNotIn("7cr2", pb_codes, quality)

            bw_codes = [
                b["code"]
                for b in charview.build_bases(self.mgr, support.base("uhn"), quality)
            ]
            self.assertIn("uhn", bw_codes, quality)
            self.assertNotIn("rar", bw_codes, quality)

        tb_codes = [
            b["code"]
            for b in charview.build_bases(self.mgr, support.base("utc"), "magic")
        ]
        self.assertIn("utc", tb_codes)
        self.assertNotIn("rbe", tb_codes)

    def test_find_items_lists_plain_base_once_and_keeps_uniques_and_wirts_leg(self):
        app = appmod.App(
            port=0,
            save_dir=str(self.save),
            data_dir=str(self.tmp / "editor"),
            model_url="http://127.0.0.1:9",
        )
        app.mgr, app.problem = self.mgr, ""
        app.warm()
        try:
            pb_name = support.base("7cr")
            pb_rows = app.find_items(pb_name)["items"]
            pb_items = [
                r
                for r in pb_rows
                if r["kind"] == "item" and r["label"].startswith(f"{pb_name} (")
            ]
            self.assertEqual(len(pb_items), 1, pb_rows)
            self.assertEqual(app.rv.cat.entries[pb_items[0]["n"]].code, "7cr")
            self.assertNotIn(
                "7cr2",
                [
                    app.rv.cat.entries[r["n"]].code
                    for r in pb_rows
                    if r["kind"] == "item"
                ],
            )
            if support.BASE_STRINGS:
                pb_uniques = [r["label"] for r in pb_rows if r["kind"] == "unique"]
                self.assertEqual(len(pb_uniques), 2, pb_rows)
                self.assertTrue(
                    any(u.startswith("Lightsabre (") for u in pb_uniques), pb_uniques
                )
                self.assertTrue(
                    any(u.startswith("Azurewrath (") for u in pb_uniques), pb_uniques
                )

            bw_rows = app.find_items(support.base("uhn"))["items"]
            bw_item_codes = [
                app.rv.cat.entries[r["n"]].code for r in bw_rows if r["kind"] == "item"
            ]
            self.assertIn("uhn", bw_item_codes)
            self.assertNotIn("rar", bw_item_codes)
            self.assertIn(
                "rar",
                [
                    app.rv.cat.entries[r["n"]].code
                    for r in bw_rows
                    if r["kind"] == "unique"
                ],
            )

            tb_rows = app.find_items(support.base("utc"))["items"]
            tb_item_codes = [
                app.rv.cat.entries[r["n"]].code for r in tb_rows if r["kind"] == "item"
            ]
            self.assertIn("utc", tb_item_codes)
            self.assertNotIn("rbe", tb_item_codes)
            self.assertIn(
                "rbe",
                [
                    app.rv.cat.entries[r["n"]].code
                    for r in tb_rows
                    if r["kind"] == "unique"
                ],
            )

            leg_rows = app.find_items(support.base("leg"))["items"]
            self.assertIn(
                "leg",
                [
                    app.rv.cat.entries[r["n"]].code
                    for r in leg_rows
                    if r["kind"] == "item"
                ],
            )
        finally:
            app.trial.close()
