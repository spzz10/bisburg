"""The Character tab marks what the game does not count: a charm outside the bottom four
inventory rows or beside another copy of its unique, worn gear the character's Strength or
Dexterity cannot hold up (per weapon set), and mercenary gear above the mercenary's stats.
`gear_stats` is the fewest stat points that put the character's on, the lower item first so
its own +Strength counts for the next."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from localedit import charview
from pd2save import merc as mercmod
from pd2save.d2s import Character
from pd2save.ops import SaveManager

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import EEEEE, TABLES, Sandbox
except unittest.SkipTest as e:
    EEEEE, TABLES, Sandbox, NO_DATA = None, None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

TOP_ROWS = "not in the bottom four inventory rows"


def worn(v: dict) -> list[dict]:
    return [i for i in v["items"] if i.get("mode") == 1]


def flagged(v: dict) -> list[dict]:
    return [i for i in v["items"] if i.get("inactive") or i.get("inactive_set2")]


def spend(v: dict, less_str: int = 0, less_dex: int = 0) -> dict:
    """The set_stats arguments the page's Stats for gear button sends; `less_str` and
    `less_dex` points short."""
    gs = v["gear_stats"]
    args = {"name": v["name"], "statpts": gs["statpts"] + less_str + less_dex}
    if gs["spend_str"]:
        args["strength"] = gs["strength"] - less_str
    if gs["spend_dex"]:
        args["dexterity"] = gs["dexterity"] - less_dex
    return args


@unittest.skipIf(NO_DATA, NO_DATA)
class TestCharacters(Sandbox):
    def test_respec_marks_gear_and_gear_stats_puts_it_back_on(self):
        files = sorted(self.save.glob("*.d2s"))
        names = [Character.parse(f.read_bytes(), TABLES).name for f in files]
        solved = 0
        for name in names:
            self.mgr.run("respec", {"name": name, "stats": True})
            v = charview.view(self.mgr, name)
            if "gear_stats" not in v:
                continue
            solved += 1
            gs = v["gear_stats"]
            st = v["stats"]
            self.assertTrue(flagged(v), name)
            self.assertGreater(gs["spend_str"] + gs["spend_dex"], 0)
            self.assertEqual(gs["strength"], st["strength"] + gs["spend_str"])
            self.assertEqual(gs["dexterity"], st["dexterity"] + gs["spend_dex"])
            self.assertEqual(
                gs["statpts"], st["statpts"] - gs["spend_str"] - gs["spend_dex"]
            )
            # exactly the points it asks for is enough (the greedy pass may go over them
            # before the trim brings it down); one fewer is not. set_stats below sets
            # statpts outright, so nothing needs putting back
            exact = gs["spend_str"] + gs["spend_dex"]
            self.mgr.run("set_stats", {"name": name, "statpts": exact})
            tight = charview.view(self.mgr, name).get("gear_stats")
            self.assertIsNotNone(tight, name)
            self.assertEqual(
                (tight["spend_str"], tight["spend_dex"], tight["statpts"]),
                (gs["spend_str"], gs["spend_dex"], 0),
                name,
            )
            self.mgr.run("set_stats", {"name": name, "statpts": exact - 1})
            self.assertNotIn("gear_stats", charview.view(self.mgr, name), name)
            self.mgr.run("set_stats", {"name": name, "statpts": st["statpts"]})
            for k, less in (
                ("spend_str", {"less_str": 1}),
                ("spend_dex", {"less_dex": 1}),
            ):
                if gs[k]:  # one point short leaves an item off: nothing overspent
                    self.mgr.run("set_stats", spend(v, **less))
                    self.assertTrue(flagged(charview.view(self.mgr, name)), (name, k))
            self.mgr.run("set_stats", spend(v))
            after = charview.view(self.mgr, name)
            self.assertEqual(flagged(after), [], name)
            self.assertNotIn("gear_stats", after)
        self.assertGreater(solved, 0, "no test character wears gear above its base")


@unittest.skipIf(NO_DATA, NO_DATA)
class TestNewCharacter(unittest.TestCase):
    """A level-90 Paladin made from the level-1 template in a temporary Save folder."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(suffix="_bisburg"))
        save = self.tmp / "Save"
        save.mkdir()
        self.mgr = SaveManager(
            save, None, self.tmp / "data", tables=TABLES, game_running=lambda: False
        )
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.name = "Gearcheck"
        self.mgr.run(
            "new_character",
            {"name": self.name, "char_class": "Paladin", "level": 90},
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def view(self) -> dict:
        return charview.view(self.mgr, self.name)

    def unique(self, index: str) -> int:
        return next(i for i, r in enumerate(TABLES.uniques) if r.get("index") == index)

    def forge(self, index: str, x: int, y: int) -> str:
        spec = {"quality": "unique", "id": self.unique(index)}
        args = {"owner": self.name, "spec": spec, "where": "inventory", "x": x, "y": y}
        return self.mgr.run("forge_item", args)["added"]

    def by_key(self, v: dict, key: str) -> dict:
        return next(i for i in v["items"] if i["key"] == key)

    def test_charms_count_only_in_the_bottom_rows_and_once_per_unique(self):
        key = self.forge("Annihilus", 9, 0)
        self.assertEqual(self.by_key(self.view(), key)["inactive"], TOP_ROWS)
        args = {"owner": self.name, "key": key, "where": "inventory", "x": 9, "y": 4}
        self.mgr.run("item_move", args)
        v = self.view()
        one = next(i for i in v["items"] if "Annihilus" in i["name"])
        self.assertNotIn("inactive", one)
        self.assertNotIn("inactive_set2", one)
        self.forge("Annihilus", 9, 7)
        both = [i for i in self.view()["items"] if "Annihilus" in i["name"]]
        self.assertEqual(len(both), 2)
        for i in both:
            self.assertTrue(i["inactive"].startswith("another copy"), i["inactive"])

    def test_strength_belt_goes_first_and_holds_up_the_monarchs(self):
        self.mgr.run("set_stats", {"name": self.name, "strength": 400})
        belt = self.unique("Thudergod's Vigor")
        self.mgr.run(
            "equip_item",
            {"name": self.name, "forge": {"quality": "unique", "id": belt}},
        )
        for ws in (1, 2):
            args = {"name": self.name, "code": "uit", "slot": "left hand"}
            self.mgr.run("equip_item", {**args, "weapon_set": ws})
        self.mgr.run("respec", {"name": self.name, "stats": True})
        v = self.view()
        on = {i["location"]: i for i in worn(v)}
        self.assertIn("needs strength", on[8]["inactive"])  # the belt
        self.assertIn("needs strength", on[5]["inactive"])  # Monarch, set I
        self.assertIn("needs strength", on[12]["inactive"])  # Monarch, set II

        ch = self.mgr.load_char(self.name)[1]
        tg = next(o for o in ch.items.items if o.mode == 1 and o.location == 8)
        plus = sum(s["value"] for s in tg.stats if s.get("stat") == "strength")
        need = on[5]["req"]["str"]
        base = v["stats"]["strength"]
        self.assertGreater(plus, 0)
        gs = v["gear_stats"]
        # the belt (its own need below the Monarch's) goes on first; its +Strength counts
        self.assertEqual((gs["spend_str"], gs["spend_dex"]), (need - base - plus, 0))
        self.assertEqual(gs["strength"], need - plus)
        self.assertEqual(gs["statpts"], v["stats"]["statpts"] - gs["spend_str"])

        self.mgr.run("set_stats", spend(v, less_str=1))
        short = {i["location"]: i for i in worn(self.view())}
        self.assertNotIn("inactive", short[8])
        self.assertIn("needs strength", short[5]["inactive"])

        self.mgr.run("set_stats", spend(v))
        after = self.view()
        self.assertEqual(flagged(after), [])
        self.assertNotIn("gear_stats", after)

    def test_mercenary_gear_above_its_stats(self):
        self.mgr.run("set_mercenary", {"name": self.name, "type": 0, "level": 30})
        self.mgr.run("merc_equip", {"name": self.name, "code": "plt"})
        v = self.view()
        self.assertEqual(
            [i.get("inactive") for i in v["mercenary"]["items"] if i["mode"] == 1],
            [None],
        )
        # the mercenary back at level 1, its plate still on (no page op leaves it so)
        p, ch = self.mgr.load_char(self.name)
        hdr = mercmod.header(ch.prefix)
        info = mercmod.types(TABLES)[hdr["id"]]
        exp = mercmod.exp_for_level(info["exp_per_lvl"], 1)
        mercmod.write_header(
            ch.prefix,
            flags=hdr["flags"],
            seed=hdr["seed"],
            name_index=hdr["name_index"],
            mid=hdr["id"],
            exp=exp,
        )
        p.write_bytes(ch.to_bytes())
        v = self.view()
        self.assertEqual(v["mercenary"]["level"], 1)
        plate = next(i for i in v["mercenary"]["items"] if i["mode"] == 1)
        self.assertIn("needs strength", plate["inactive"])
        self.assertNotIn("gear_stats", v)


if __name__ == "__main__":
    unittest.main()
