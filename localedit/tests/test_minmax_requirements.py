"""Min-max gear never plans, offers or writes an edit that leaves worn gear unwearable: either weapon set's,
or the mercenary's; a batch whose steps fit together (a +Strength roll made perfect for an upgraded base) runs."""

from __future__ import annotations

import unittest

from localedit import charview
from pd2save.items import MODE_EQUIPPED
from pd2save.ops import Refused

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, Sandbox, NO_DATA = None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "Phasinghydravid"  # a level 96 sorceress with skills, so min-max has a main skill


def _row(rows: list, want: dict) -> int:
    return next(
        i for i, r in enumerate(rows) if all(r.get(k) == v for k, v in want.items())
    )


@unittest.skipIf(NO_DATA, NO_DATA)
class MinMaxRequirements(Sandbox):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.shako = _row(TABLES.uniques, {"index": "Harlequin Crest"})
        cls.magefist = _row(TABLES.uniques, {"index": "Magefist", "code": "tgl"})
        # its strength rolls 12-18
        cls.ring = _row(TABLES.uniques, {"index": "Constricting Ring"})
        cls.spirit = _row(TABLES.runes, {"Rune Name": "Spirit"})

    def bare(self, strength: int) -> None:
        """WHO with nothing worn, no charms and `strength`: only what a test puts on counts."""
        p, ch = self.mgr.load_char(WHO)
        ch.items.items[:] = [
            it
            for it in ch.items.items
            if it.mode != MODE_EQUIPPED and not TABLES.is_type(it.code, "char")
        ]
        ch.set_stat("strength", strength)
        p.write_bytes(ch.to_bytes())

    def wear(self, spec: dict, **where) -> str:
        name = self.mgr.run("equip_item", {"name": WHO, "forge": spec, **where})["item"]
        return next(
            i["key"]
            for i in self.mgr.run("items", {"owner": WHO})["items"]
            if i["name"] == name
        )

    def counted(self, weapon_set: int) -> dict:
        return {
            i["name"]: i["counted"]
            for i in self.mgr.run("sheet", {"name": WHO, "weapon_set": weapon_set})[
                "items"
            ]
        }

    def spirit_on_set_two(self) -> str:
        """Spirit (str 132) on weapon set II, worn only thanks to the +10 strength Perfect Amethyst in the Shako."""
        self.bare(125)
        shako = self.wear(
            {
                "quality": "unique",
                "id": self.shako,
                "sockets": 2,
                "fillers": ["gpv", "gcr"],
            },
            slot="head",
        )
        self.wear(
            {"quality": "runeword", "id": self.spirit, "base": "uit"}, weapon_set=2
        )
        self.assertIs(self.counted(2)["Spirit (Monarch)"], True)
        return shako

    def backups(self) -> list:
        d = self.mgr.backup_dir
        return sorted(d.rglob("*")) if d.exists() else []

    def refused(self, steps: list) -> str:
        """The batch is refused when tried and when made, nothing written and no backup made."""
        path = self.save / f"{WHO}.d2s"
        data = path.read_bytes()
        backups = self.backups()
        with self.assertRaises(Refused):
            charview.describe(self.mgr, "minmax_apply", {"name": WHO, "steps": steps})
        with self.assertRaises(Refused) as e:
            self.mgr.run("minmax_apply", {"name": WHO, "steps": steps})
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.backups(), backups)
        return str(e.exception)

    def test_weapon_set_one_plan_keeps_the_strength_gem_set_two_needs(self):
        shako = self.spirit_on_set_two()
        plan = self.mgr.run(
            "minmax_plan",
            {"name": WHO, "weapon_set": 1, "kinds": ["fillers"], "merc": False},
        )
        steps = plan["apply"]["args"]["steps"]
        fillers = next(st["changes"]["fillers"] for st in steps if st["key"] == shako)
        # the Perfect Amethyst stays; the Chipped Ruby beside it is still upgraded
        self.assertEqual(fillers[0], {"from": 0})
        self.assertNotEqual(fillers[1], {"from": 1})
        self.mgr.run("minmax_apply", {"name": WHO, "steps": steps})
        self.assertIs(self.counted(2)["Spirit (Monarch)"], True)
        self.char(WHO)

    def test_an_unwearable_upgraded_base_is_never_offered(self):
        self.bare(125)  # Battle Gauntlets need 88 strength, Crusader Gauntlets 151
        gloves = self.wear({"quality": "unique", "id": self.magefist}, slot="gloves")
        opts = self.mgr.run(
            "minmax_options",
            {"name": WHO, "weapon_set": 1, "kinds": ["base"], "merc": False},
        )
        mine = next(it for it in opts["items"] if it["key"] == gloves)
        self.assertEqual([o["base_code"] for o in mine["options"]["base"]], ["xtg"])
        plan = self.mgr.run(
            "minmax_plan",
            {"name": WHO, "weapon_set": 1, "kinds": ["base"], "merc": False},
        )
        self.assertNotIn(
            "utg",
            [st["changes"].get("upgrade") for st in plan["apply"]["args"]["steps"]],
        )

        # a level 50 mercenary (Crusader Gauntlets need level 57) gets the same
        self.mgr.run("set_mercenary", {"name": WHO, "level": 50})
        self.mgr.run(
            "merc_equip",
            {"name": WHO, "forge": {"quality": "unique", "id": self.magefist}},
        )
        opts = self.mgr.run(
            "minmax_options", {"name": WHO, "kinds": ["base"], "merc": True}
        )
        merc = next(
            it
            for it in opts["items"]
            if it.get("merc") and it["name"].startswith("Magefist")
        )
        self.assertEqual([o["base_code"] for o in merc["options"]["base"]], ["xtg"])
        why = self.refused(
            [{"key": merc["key"], "changes": {"upgrade": "utg"}, "merc": True}]
        )
        self.assertIn("Magefist", why)

    def test_minmax_apply_refuses_unwearable_batches_and_runs_ones_that_fit_together(
        self,
    ):
        shako = self.spirit_on_set_two()
        why = self.refused(
            [
                {
                    "key": shako,
                    "changes": {
                        "fillers": ["gcr", {"from": 1}],
                        "unsocket_to": "stash",
                    },
                }
            ]
        )
        self.assertIn("Spirit", why)

        # with the ring's 12 strength 147; with it made perfect (18) 153: Crusader Gauntlets (151) fit
        self.bare(135)
        gloves = self.wear({"quality": "unique", "id": self.magefist}, slot="gloves")
        ring = self.wear({"quality": "unique", "id": self.ring, "rolls": {"u5": 12}})
        upgrade = {"key": gloves, "changes": {"upgrade": "utg"}}
        self.assertIn("Magefist", self.refused([upgrade]))
        both = [upgrade, {"key": ring, "changes": {"perfect": True}}]
        self.assertIn(
            "min-max 2 items",
            charview.describe(self.mgr, "minmax_apply", {"name": WHO, "steps": both}),
        )
        self.mgr.run("minmax_apply", {"name": WHO, "steps": both})
        self.assertIs(self.counted(1)["Magefist (Crusader Gauntlets)"], True)
        self.char(WHO)
