"""An item copied in memory (Item.copy, sheet._clone, item_move / item_copy, the import carry) keeps
every decoded field of the original: Put on checks an automagic affix's level on the copy, the note
on a moved charm names it as its tooltip does, and the key item_copy returns is the one read back."""

from __future__ import annotations

import dataclasses
import unittest

from pd2save import forge, sheet
from pd2save.d2s import Character
from pd2save.items import Item
from pd2save.ops import Refused, item_keys
from pd2save.tables import CLASS_CODES

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import SAVES, TABLES, Sandbox, base
except unittest.SkipTest as e:
    SAVES, TABLES, NO_DATA = [], None, str(e)
    Sandbox = unittest.TestCase
else:
    NO_DATA = ""

BASE = "pa1"  # a Paladin shield: it has automagic rows (the fixture character is a Paladin)
PALADIN = CLASS_CODES.index("pal")


def _automagic_spec() -> dict | None:
    """A magic BASE with the automagic row of the highest levelreq and a suffix needing level 5 at most."""
    am = forge.options(TABLES, "automagic", "", BASE, 60, "magic", None, 50)["results"]
    sufs = [
        r
        for r in forge.options(TABLES, "affix", "", BASE, 60, "magic", None, 400)[
            "results"
        ]
        if r["suffix"] and r["levelreq"] <= 5
    ]
    if not am or not sufs:
        return None
    top = max(am, key=lambda r: r["levelreq"])
    spec = {"quality": "magic", "base": BASE, "ilvl": 60, "automagic": top["id"]}
    for suf in sufs:  # the first suffix the automagic row can go with
        try:
            forge.build(TABLES, dict(spec, prefixes=[], suffixes=[suf["id"]]))
        except forge.ForgeError:
            continue
        return dict(spec, prefixes=[], suffixes=[suf["id"]])
    return None


def _forged(spec: dict) -> Item:
    return forge.build(TABLES, spec)[0]


@unittest.skipIf(NO_DATA, NO_DATA)
class ItemCopyTest(unittest.TestCase):
    def assert_same(self, it: Item, dup: Item) -> None:
        for f in dataclasses.fields(Item):
            self.assertEqual(getattr(dup, f.name), getattr(it, f.name), f.name)
        self.assertIsNot(dup.raw, it.raw)
        self.assertEqual(
            dup.requirements(TABLES, PALADIN), it.requirements(TABLES, PALADIN)
        )

    def test_clone_keeps_every_field(self):
        spec = _automagic_spec()
        if spec is None:
            self.skipTest(f"no automagic row and low suffix for {BASE}")
        sup = forge.options(TABLES, "superior", "", BASE, 60, None, None, 50)["results"]
        if not sup:
            self.skipTest(f"no superior row for {BASE}")
        magic = _forged(spec)
        self.assertTrue(magic.automagic)
        superior = _forged({"quality": "superior", "base": BASE, "id": sup[0]["id"]})
        self.assertGreaterEqual(superior.quality_row, 0)
        for it in (magic, superior):
            with self.subTest(it.quality):
                dup = sheet._clone(it)
                self.assert_same(it, dup)
                self.assertIs(
                    dup.children, it.children
                )  # without children=True: the same list
                dup.set_position(
                    1, 5, 5, 0, 0
                )  # the copy's own bytes: the original stays
                self.assertNotEqual(bytes(dup.raw), bytes(it.raw))

    def test_copy_with_children_copies_each_child(self):
        for path in SAVES:
            ch = Character.parse(path.read_bytes(), TABLES)
            it = next((o for o in ch.items.items if o.children), None)
            if it is None:
                continue
            dup = it.copy(children=True)
            self.assertIsNot(dup.children, it.children)
            for c, d in zip(it.children, dup.children, strict=True):
                self.assert_same(
                    c, d
                )  # gem too: the key counts a socketed rune compact
            self.assertEqual(dup.to_bytes(), it.to_bytes())
            return
        self.skipTest("no fixture item with socketed items")


@unittest.skipIf(NO_DATA, NO_DATA)
class ItemCopyOpsTest(Sandbox):
    def test_put_on_checks_the_automagic_level(self):
        spec = _automagic_spec()
        if spec is None:
            self.skipTest(f"no automagic row and low suffix for {BASE}")
        ch = self.char()
        if ch.class_id != PALADIN:
            self.skipTest("the fixture character is not a Paladin")
        need = _forged(spec).requirements(TABLES, ch.class_id)["level"]
        if need <= 10:
            self.skipTest(f"{BASE}'s automagic rows need level 10 at most")
        self.mgr.run("set_level", {"name": self.name, "level": 10})
        path = self.save / f"{self.name}.d2s"
        before = path.read_bytes()
        with self.assertRaises(Refused) as cm:
            self.mgr.run("equip_item", {"name": self.name, "forge": spec})
        self.assertIn(f"needs level {need} (has 10)", str(cm.exception))
        self.assertEqual(path.read_bytes(), before)  # nothing written
        self.mgr.run("set_level", {"name": self.name, "level": need})
        self.mgr.run("set_stats", {"name": self.name, "strength": 500})
        self.mgr.run("equip_item", {"name": self.name, "forge": spec})
        worn = [
            i
            for i in self.mgr.run("items", {"owner": self.name})["items"]
            if i["code"] == BASE and i["where"].startswith("equipped")
        ]
        self.assertEqual(len(worn), 1)

    def test_moved_charm_note_names_the_item(self):
        for path in SAVES:
            who = path.stem
            view = self.mgr.run("items", {"owner": who})["items"]
            charm = next(
                (
                    i
                    for i in view
                    if TABLES.is_type(i["code"], "char")
                    and not TABLES.is_type(i["code"], "chap")
                    and i["name"] != base(i["code"])
                ),
                None,
            )
            if charm is not None:
                break
        else:
            self.skipTest("no fixture charm named other than its base")
        used = {
            (i["x"] + dx, i["y"] + dy)
            for i in view
            if i["where"].startswith("inventory")
            for dx in range(i["w"])
            for dy in range(i["h"])
        }
        cell = next(
            (
                (x, y)
                for y in range(4)
                for x in range(10 - charm["w"] + 1)
                if y + charm["h"] <= 4
                and not any(
                    (x + dx, y + dy) in used
                    for dx in range(charm["w"])
                    for dy in range(charm["h"])
                )
            ),
            None,
        )
        if cell is None:
            self.skipTest(f"no free cell in inventory rows 0-3 of {who}")
        res = self.mgr.run(
            "item_move",
            {
                "owner": who,
                "key": charm["key"],
                "where": "inventory",
                "x": cell[0],
                "y": cell[1],
            },
        )
        self.assertTrue(
            any(
                n.startswith(f"{charm['name']} is in inventory row")
                for n in res.get("notes", [])
            ),
            res.get("notes"),
        )
        after = self.mgr.run("items", {"owner": who})["items"]
        self.assertEqual(
            len(after), len(view)
        )  # a move in the same owner: the original is gone

    def test_copy_key_is_read_back(self):
        for path in SAVES:
            ch = self.char(path.stem)
            keys = item_keys(ch.items.items)
            idx = next((n for n, o in enumerate(ch.items.items) if o.children), None)
            if idx is not None:
                break
        else:
            self.skipTest("no fixture item with socketed items")
        res = self.mgr.run(
            "item_copy", {"owner": path.stem, "key": keys[idx], "where": "stash"}
        )
        view = self.mgr.run("items", {"owner": path.stem})["items"]
        got = next((i for i in view if i["key"] == res["item"]), None)
        self.assertIsNotNone(got, res["item"])
        self.assertTrue(got["where"].startswith("stash"), got["where"])


if __name__ == "__main__":
    unittest.main()
