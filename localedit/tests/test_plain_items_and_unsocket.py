"""A new plain base is made at item level 99 (starting gear at 1), so a new Monarch takes 4 sockets and offers
Spirit; sockets are capped as the game caps them; an ethereal armour saves its raised defense. An existing low
item-level base that already has more sockets keeps them in Edit item. What comes out of a socket is a clean
loose item: a gem or rune made plain (quantity 1, no stat list, not compact), a jewel with its own rolls."""

from __future__ import annotations

import re
import unittest

from localedit import charview
from pd2save import armory, forge, itemedit, items
from pd2save.bits import BitWriter, get_bits, set_bits
from pd2save.d2s import Character, SharedStash
from pd2save.items import (
    MODE_SOCKET,
    MODE_STORED,
    OFF_CODE,
    base_max_durability,
    build_item,
    ethereal_defense,
    parse_item,
)
from pd2save.ops import Refused, item_keys, stash_counter_of

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import STASH, TABLES, Sandbox
except unittest.SkipTest as e:
    TABLES, STASH, Sandbox, NO_DATA = None, None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

# the 7-bit item level: after the code, 3 bits of filled sockets and the 32-bit guid
ILVL_AT = OFF_CODE + 32 + 3 + 32
EVERYWHERE = "inventory,stash,cube"


def rune_with_stats(code: str):
    """A full (not compact) rune carrying a stat list (+50 attack rating), as a socketed rune the game added its
    mods to was saved by older builds."""
    it = build_item(TABLES, code, guid=5)
    at = itemedit.decode(it, TABLES).lists_at
    w = BitWriter()
    for pos in range(0, at, 32):
        n = min(32, at - pos)
        w.write(get_bits(it.raw, pos, n), n)
    armory._write_stats(w, TABLES, {(19, 0): 50})
    w.align()
    out = parse_item(w.getvalue(), 0, TABLES)[0]
    assert out.stats and not out.compact
    return out


@unittest.skipIf(NO_DATA, NO_DATA)
class Built(unittest.TestCase):
    def test_new_plain_bases_are_item_level_99_and_starting_gear_1(self):
        self.assertEqual(build_item(TABLES, "uit").ilvl, 99)
        self.assertEqual(build_item(TABLES, "uit", starter=True).ilvl, 1)
        self.assertEqual(build_item(TABLES, "uit", ilvl=30).ilvl, 30)
        self.assertEqual(build_item(TABLES, "uit", ilvl=0).ilvl, 1)
        self.assertEqual(build_item(TABLES, "uit", ilvl=150).ilvl, 99)

    def test_sockets_are_capped_by_item_level_and_base(self):
        with self.assertRaises(ValueError):
            build_item(TABLES, "uit", ilvl=1, sockets=4)  # shie MaxSock1 3
        self.assertEqual(build_item(TABLES, "uit", ilvl=1, sockets=3).sockets, 3)
        self.assertEqual(build_item(TABLES, "uit", ilvl=99, sockets=4).sockets, 4)
        for bad in (5, -1):
            with self.assertRaises(ValueError):
                build_item(TABLES, "uit", sockets=bad)
        with self.assertRaises(ValueError):
            build_item(TABLES, "r01", sockets=1)

    def test_one_socket_cap_for_build_item_and_the_forge(self):
        self.assertIs(forge.max_sockets, items.max_sockets)
        caps = [items.max_sockets(TABLES, "uit", lv) for lv in (1, 25, 26, 40, 41, 99)]
        self.assertEqual(
            caps, [3, 3, 3, 3, 4, 4]
        )  # shie MaxSock1 3, MaxSock25 3, MaxSock40 4
        self.assertEqual(items.max_sockets(TABLES, "r01", 99), 0)  # gemsockets 0
        self.assertEqual(items.max_sockets(TABLES, "zzz", 99), 0)  # unknown code

    def test_ethereal_armour_saves_its_raised_defense(self):
        d = TABLES.item("utp")
        self.assertEqual(build_item(TABLES, "utp").defense, d.maxac)
        eth = build_item(TABLES, "utp", ethereal=True)
        self.assertEqual(eth.defense, ethereal_defense(d.maxac))
        self.assertEqual(eth.durability, (base_max_durability(d, True),) * 2)


@unittest.skipIf(NO_DATA, NO_DATA)
class Saved(Sandbox):
    def add(self, code: str, where: str = "stash", **kw) -> str:
        args = {"owner": self.name, "code": code, "where": where, **kw}
        return self.mgr.run("item_add", args)["added"][0]

    def item(self, key: str):
        items = self.char().items.items
        return items[item_keys(items).index(key)]

    def patch(self, key: str, fn) -> None:
        """Change an item in the save file directly, as an older build or another tool wrote it."""
        path = self.save / "eeeee.d2s"
        ch = Character.parse(path.read_bytes(), TABLES)
        items = ch.items.items
        fn(items, item_keys(items).index(key))
        path.write_bytes(ch.to_bytes())

    def loose(self, code: str) -> list:
        return [
            o
            for o in self.char().items.items
            if o.mode == MODE_STORED and o.code.strip() == code
        ]

    def assert_plain_rune(self, it, code: str):
        self.assertEqual(it.code.strip(), code)
        self.assertEqual((it.quantity, it.stats, it.compact), (1, [], False))
        stash = SharedStash.parse((self.save / STASH.name).read_bytes(), TABLES)
        self.assertEqual(stash_counter_of(TABLES, stash, it), (code, 1))

    def test_new_monarch_takes_four_sockets_and_offers_spirit(self):
        key = self.add("uit")
        self.assertEqual(self.item(key).ilvl, 99)
        pv = self.mgr.run("item_edit_preview", {"owner": self.name, "key": key})
        self.assertEqual(pv["options"]["sockets"]["max"], 4)
        self.assertTrue(pv["options"]["sockets"]["changeable"])
        rws = charview.item_options(self.mgr, self.name, key)["runewords"]
        self.assertIn("Spirit", [r["name"] for r in rws])

    def test_ethereal_archon_plate_round_trips(self):
        d = TABLES.item("utp")
        key = self.add("utp", ethereal=True)
        before = bytes(self.item(key).raw)
        self.assertEqual(self.item(key).defense, ethereal_defense(d.maxac))
        off = self.mgr.run(
            "item_edit",
            {"owner": self.name, "key": key, "changes": {"ethereal": False}},
        )
        self.assertEqual(self.item(off["key"]).defense, d.maxac)
        on = self.mgr.run(
            "item_edit",
            {"owner": self.name, "key": off["key"], "changes": {"ethereal": True}},
        )
        self.assertEqual(bytes(self.item(on["key"]).raw), before)

    def test_existing_low_level_four_socket_monarch_keeps_its_sockets(self):
        key = self.add("uit", sockets=4)

        def to_ilvl_1(items, i):
            raw = bytearray(items[i].raw)
            set_bits(raw, ILVL_AT, 7, 1)
            items[i] = parse_item(bytes(raw), 0, TABLES)[0]

        self.patch(key, to_ilvl_1)
        key = next(
            k
            for k, o in zip(item_keys(self.char().items.items), self.char().items.items)
            if o.code == "uit "
        )
        self.assertEqual((self.item(key).ilvl, self.item(key).sockets), (1, 4))
        pv = self.mgr.run("item_edit_preview", {"owner": self.name, "key": key})
        self.assertEqual(pv["options"]["sockets"]["max"], 4)
        rws = charview.item_options(self.mgr, self.name, key)["runewords"]
        self.assertIn("Spirit", [r["name"] for r in rws if len(r["runes"]) == 4])
        with self.assertRaises(Refused):
            self.mgr.run(
                "item_edit_preview",
                {"owner": self.name, "key": key, "changes": {"sockets": 5}},
            )

    def test_unsocketed_runes_come_out_plain(self):
        key = self.add("uit", sockets=2)
        key = self.mgr.run(
            "item_edit",
            {"owner": self.name, "key": key, "changes": {"fillers": ["r01", "r02"]}},
        )["key"]
        self.assertTrue(all(c.compact for c in self.item(key).children))

        def stat_rune(items, i):
            c = rune_with_stats("r01")
            c.set_position(MODE_SOCKET, 0, 0, 0, 0)
            items[i].children[0] = c

        self.patch(key, stat_rune)
        self.assertTrue(self.item(key).children[0].stats)
        res = self.mgr.run(
            "item_edit",
            {
                "owner": self.name,
                "key": key,
                "changes": {"fillers": [], "unsocket_to": EVERYWHERE},
            },
        )
        self.assertEqual(res["unsocketed_to"], ["inventory", "inventory"])
        (el,), (eld,) = self.loose("r01"), self.loose("r02")
        self.assert_plain_rune(el, "r01")  # had a stat list
        self.assert_plain_rune(eld, "r02")  # was compact
        el_key = item_keys(self.char().items.items)[self.char().items.items.index(el)]
        put = self.mgr.run("stash_put", {"owner": self.name, "key": el_key})
        self.assertEqual(put["changes"]["r01"][1] - put["changes"]["r01"][0], 1)

    def test_minmax_unsocket_keeps_a_unique_jewel_and_frees_a_compact_rune(self):
        facet = next(
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("code", "").strip() == "jew"
        )
        spec = {"quality": "unique", "id": facet, "base": "jew"}
        key = self.add("uit", sockets=2)
        key = self.mgr.run(
            "item_edit",
            {"owner": self.name, "key": key, "changes": {"fillers": ["r01", spec]}},
        )["key"]
        jewel = self.item(key).children[1]
        was = (jewel.describe(TABLES)["name"], jewel.unique_id, jewel.stats)
        steps = [{"key": key, "changes": {"fillers": [], "unsocket_to": EVERYWHERE}}]
        res = self.mgr.run("minmax_apply", {"name": self.name, "steps": steps})
        self.assertEqual([u["to"] for u in res["unsocketed"]], ["inventory"] * 2)
        (el,) = self.loose("r01")
        self.assert_plain_rune(el, "r01")
        (out,) = self.loose("jew")
        self.assertEqual((out.describe(TABLES)["name"], out.unique_id, out.stats), was)

    def test_place_unsocketed_takes_a_place_list(self):
        ch = Character.parse((self.save / "eeeee.d2s").read_bytes(), TABLES)
        it = build_item(TABLES, "r01", guid=1)
        place = self.mgr._place_unsocketed
        self.assertEqual(
            place(ch.items.items, it, EVERYWHERE, ch.class_id), "inventory"
        )
        self.assertEqual(place(ch.items.items, it, "cube, stash", ch.class_id), "stash")
        with self.assertRaises(Refused):
            place(ch.items.items, it, "nowhere", ch.class_id)

    def test_minmax_apply_takes_from_one_stack_across_steps(self):
        stack = self.add("r01", where="inventory", quantity=3)
        one, four = self.add("uit", sockets=1), self.add("uit", sockets=4)

        def step(key: str, n: int) -> dict:
            return {"key": key, "changes": {"fillers": [{"key": stack}] * n}}

        with self.assertRaisesRegex(Refused, "at most 3"):  # 1 + 3 off a stack of 3
            self.mgr.run(
                "minmax_apply",
                {"name": self.name, "steps": [step(one, 1), step(four, 3)]},
            )
        res = self.mgr.run(
            "minmax_apply", {"name": self.name, "steps": [step(one, 1), step(four, 1)]}
        )
        self.assertEqual(res["unstacked"], {stack: 2})
        self.assertEqual([o.quantity for o in self.loose("r01")], [1])
        sockets = sorted(
            len(o.children) for o in self.char().items.items if o.code == "uit "
        )
        self.assertEqual(sockets, [1, 1])

    def test_minmax_refuses_a_stored_item_both_edited_and_socketed(self):
        stack = self.add("r01", where="inventory", quantity=3)
        four = self.add("uit", sockets=4)
        path = self.save / "eeeee.d2s"
        before = path.read_bytes()
        edit = {"key": stack, "changes": {"quantity": 5}}
        fill = {"key": four, "changes": {"fillers": [{"key": stack}]}}
        why = re.escape(
            f"stored item {stack} is both edited and put in a socket: split it into two batches"
        )
        for steps in ([edit, fill], [fill, edit]):
            with self.assertRaisesRegex(Refused, why):
                self.mgr._minmax_apply(self.name, steps, write=False)
            with self.assertRaisesRegex(Refused, why):
                self.mgr.run("minmax_apply", {"name": self.name, "steps": steps})
        self.assertEqual(path.read_bytes(), before)
