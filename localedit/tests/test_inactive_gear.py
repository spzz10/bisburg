"""The Character tab marks what the game does not count: a charm outside the bottom four
inventory rows or beside another copy of its unique, worn gear the character's Strength or
Dexterity cannot hold up (per weapon set), and mercenary gear above the mercenary's stats.
`gear_stats` is the fewest stat points that put the character's on, the lower item first so
its own +Strength counts for the next."""

from __future__ import annotations

import dataclasses
import shutil
import tempfile
import unittest
from pathlib import Path

from localedit import charview
from pd2save import merc as mercmod
from pd2save import sheet as sheetmod
from pd2save.d2s import Character
from pd2save.items import FLAG_IDENTIFIED, MODE_EQUIPPED, Item
from pd2save.ops import Refused, SaveManager
from pd2save.tables import ItemDef, StatDef, Tables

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


def merc_marks(v: dict) -> list[tuple[str, str | None]]:
    """(name, why it is off) of each worn mercenary item on the Character tab."""
    return [
        (i["name"], i.get("inactive"))
        for i in v["mercenary"]["items"]
        if i["mode"] == 1
    ]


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

    def merc_state(self) -> tuple[Character, dict]:
        ch = self.mgr.load_char(self.name)[1]
        return ch, self.mgr._merc_state(ch, self.mgr._merc_types())

    def merc_key(self, loc: int) -> str:
        items = self.view()["mercenary"]["items"]
        return next(i["key"] for i in items if i["mode"] == 1 and i["location"] == loc)

    def test_mercenary_socketed_strength_holds_up_its_gear(self):
        # an Act 1 mercenary of level 45 has 88 Strength; the Ancient Armor needs 100
        self.mgr.run("set_mercenary", {"name": self.name, "type": 0, "level": 45})
        self.assertEqual(self.merc_state()[1]["stats"]["strength"], 88)
        with self.assertRaisesRegex(
            Refused, "needs strength 100; the mercenary has 88"
        ):
            self.mgr.run("merc_equip", {"name": self.name, "code": "aar"})
        # a Skull Cap with a Perfect Amethyst and a Fal Rune: +10 Strength each
        self.mgr.run("merc_equip", {"name": self.name, "code": "skp", "sockets": 2})
        fill = {"fillers": ["gpv", "r19"]}
        args = {"owner": self.name, "key": self.merc_key(1), "merc": True}
        self.mgr.run("item_edit", {**args, "changes": fill})
        self.mgr.run("merc_equip", {"name": self.name, "code": "aar"})
        self.assertEqual([why for _n, why in merc_marks(self.view())], [None, None])
        # a level change keeps the armour on (the eviction counts the sockets too)
        self.mgr.run("set_mercenary", {"name": self.name, "level": 46})
        self.assertEqual([why for _n, why in merc_marks(self.view())], [None, None])
        # taking the gems out would leave the armour unwearable: refused
        args["key"] = self.merc_key(1)
        out = {"fillers": [], "unsocket_to": "inventory"}
        with self.assertRaisesRegex(Refused, "Ancient Armor: needs strength 100"):
            self.mgr.run("item_edit", {**args, "changes": out})
        ch, st = self.merc_state()
        worn = list(ch.merc_items.items)
        helm = next(o for o in worn if o.location == 1)
        bare = dataclasses.replace(helm, children=[])
        i = worn.index(helm)
        after = worn[:i] + [bare] + worn[i + 1 :]
        problem = mercmod.edit_problem(
            TABLES, 1, st["level"], st["stats"], worn, after, i
        )
        self.assertIn("needs strength 100", problem)

    def test_mercenary_set_bonuses_and_per_level_strength_match_its_sheet(self):
        sets = {r.get("index"): i for i, r in enumerate(TABLES.sets)}
        self.mgr.run("set_mercenary", {"name": self.name, "type": 0, "level": 45})

        def same_as_sheet() -> tuple[int, int]:
            ch, st = self.merc_state()
            worn = list(ch.merc_items.items)
            have = mercmod.merc_have(st["level"], st["stats"], worn, TABLES)
            attrs = sheetmod.compute_merc(TABLES, st["info"], st["level"], worn)
            attrs = attrs["attributes"]
            got = (attrs["strength"]["value"], attrs["dexterity"]["value"])
            self.assertEqual((have["str"], have["dex"]), got)
            return got

        base = same_as_sheet()
        # Arctic Mitts alone: its partial-set lists are off
        mitts = {"quality": "set", "id": sets["Arctic Mitts"]}
        self.mgr.run("merc_equip", {"name": self.name, "forge": mitts})
        self.assertEqual(same_as_sheet(), base)
        # with the Binding: the set's two-item +5 Strength
        binding = {"quality": "set", "id": sets["Arctic Binding"]}
        self.mgr.run("merc_equip", {"name": self.name, "forge": binding})
        self.assertEqual(same_as_sheet(), (base[0] + 5, base[1]))
        # with the Furs: the Mitts' own three-item +10 Dexterity as well
        furs = {"quality": "set", "id": sets["Arctic Furs"]}
        self.mgr.run("merc_equip", {"name": self.name, "forge": furs})
        self.assertEqual(same_as_sheet(), (base[0] + 5, base[1] + 10))
        # Hellslayer on an Act 5 mercenary of level 85: +4/8 Strength per level
        self.mgr.run("set_mercenary", {"name": self.name, "type": 28, "level": 85})
        base = self.merc_state()[1]["stats"]["strength"]
        hell = {"quality": "unique", "id": self.unique("Hellslayer")}
        self.mgr.run("merc_equip", {"name": self.name, "forge": hell})
        self.assertEqual(same_as_sheet()[0], base + 5 + (4 * 85 >> 3))

    def test_mercenary_quiver_needs_its_bow_and_broken_gear_is_off(self):
        self.mgr.run("set_mercenary", {"name": self.name, "type": 0, "level": 45})
        # a quiver may go on first (D782.3); it counts once the bow is beside it
        self.mgr.run("merc_equip", {"name": self.name, "code": "aqv"})
        marks = merc_marks(self.view())
        self.assertEqual(marks, [("Blunt Arrows", "no bow in the other hand")])
        self.mgr.run("merc_equip", {"name": self.name, "code": "cbw"})
        self.assertEqual([why for _n, why in merc_marks(self.view())], [None, None])
        ch, st = self.merc_state()
        merc = {"act": 1, "level": st["level"], "stats": st["stats"]}
        worn = list(ch.merc_items.items)
        bow = next(o for o in worn if o.location == mercmod.RIGHT)
        # no durability left of its base's 36 (a plain bow saves none of its own)
        broken = dataclasses.replace(bow, durability=(0, TABLES.item("cbw").durability))
        with self.assertRaisesRegex(mercmod.MercError, "broken"):
            mercmod.check_item(TABLES, 1, st["level"], st["stats"], broken, [])
        objs = [broken if o is bow else o for o in worn]
        # the bow is off; the quiver still has it in the other hand (sheet._quiver_ok)
        off = charview._merc_inactive(TABLES, merc, objs)
        self.assertEqual(off, {objs.index(broken): "the item is broken"})
        # bolts put the bow back (the hands' pair rule) and want a crossbow
        self.mgr.run("merc_equip", {"name": self.name, "code": "cqv"})
        marks = merc_marks(self.view())
        self.assertEqual(marks, [("Light Bolts", "no crossbow in the other hand")])

    def test_mercenary_bow_swap_keeps_quiver_dexterity(self):
        self.mgr.run("set_mercenary", {"name": self.name, "type": 0, "level": 70})
        # without the quiver, a Matriarchal Bow (187 Dex) is above the level-70 Rogue's 179 Dex
        with self.assertRaisesRegex(
            Refused, "needs dexterity 187; the mercenary has 179"
        ):
            self.mgr.run("merc_equip", {"name": self.name, "code": "amb"})
        # Swiftwind Needle (+25 Dex arrow quiver) stays paired across a bow swap
        quiver = {"quality": "unique", "id": self.unique("Swiftwind Needle")}
        self.mgr.run("merc_equip", {"name": self.name, "forge": quiver})
        self.mgr.run("merc_equip", {"name": self.name, "code": "sbw"})
        self.mgr.run("merc_equip", {"name": self.name, "code": "amb"})
        ch, _st = self.merc_state()
        by_loc = {o.location: o for o in ch.merc_items.items if o.mode == MODE_EQUIPPED}
        self.assertEqual(by_loc[mercmod.RIGHT].code.strip(), "amb")
        self.assertEqual(by_loc[mercmod.LEFT].unique_id, quiver["id"])
        self.assertEqual([why for _n, why in merc_marks(self.view())], [None, None])
        # op_merc_rank's check keeps amb-style bows when the +25 Dex quiver is worn
        # (level 71 Rogue has 181 Dex: Bloodraven's Charge needs level 71 and 187 Dex)
        self.mgr.run("set_skills", {"name": self.name, "skills": {"Sacrifice": 1}})
        self.mgr.run("set_mercenary", {"name": self.name, "type": 0, "level": 71})
        ranked_with = self.mgr.run("merc_rank", {"name": self.name, "slot": "weapon"})
        dex_left = [
            lo for lo in ranked_with["left_out"] if "needs more dexterity" in lo["why"]
        ]
        self.assertEqual(dex_left, [])
        self.mgr.run("merc_unequip", {"name": self.name, "slot": "left hand"})
        ranked_without = self.mgr.run(
            "merc_rank", {"name": self.name, "slot": "weapon"}
        )
        dex_without = next(
            (
                lo
                for lo in ranked_without["left_out"]
                if lo["why"] == "needs more dexterity than the mercenary's 181"
            ),
            None,
        )
        self.assertIsNotNone(dex_without)
        self.assertTrue(
            any("Matriarchal Bow" in ex for ex in dex_without["examples"]),
            dex_without,
        )
        self.assertEqual(ranked_with["measured"], ranked_without["measured"] + 1)


# ---------------------------------------------------------------- no test data needed
PERLEVEL = "item_strength_perlevel"


def _stat(sid: int, name: str) -> StatDef:
    return StatDef(sid, name, 10, 0, 10, 0, 0, 0, 0)


def _base(code: str, ty: str, reqstr: int = 0) -> ItemDef:
    d = ItemDef(
        code, code, "armor", ty, "", 2, 2, False, 0, False, 1, 1, 20, False, 2, code, 0
    )
    d.reqstr = reqstr
    return d


def mini_tables() -> Tables:
    """Just enough of the game's tables for merc_have and check_item: strength, dexterity, one
    per-level stat (op 2: value x level >> 3, as ItemStatCost.txt has it), a helm and an armour,
    and a two-item set (add func 2: a list per further piece worn)."""
    t = Tables()
    for st in (_stat(0, "strength"), _stat(2, "dexterity"), _stat(220, PERLEVEL)):
        t.stats_by_name[st.name] = st
        t.stats_by_id[st.id] = st
    isc = [
        {
            "Stat": PERLEVEL,
            "op": "2",
            "op param": "3",
            "op base": "level",
            "op stat1": "strength",
        }
    ]
    t._extra[("ItemStatCost.txt", False)] = isc
    t.charstats = [{"class": "Amazon"}]
    t.type_equiv = {"helm": ("armo",), "tors": ("armo",)}
    t.items = {
        "hat": _base("hat", "helm"),
        "top": _base("top", "tors", reqstr=60),
        "jew": _base("jew", "jewl"),
    }
    t.sets = [
        {"index": f"Mini {c}", "set": "Mini Set", "item": c, "add func": "2"}
        for c in ("hat", "top")
    ]
    return t


def mini_item(code: str, loc: int, stats: list[dict], **kw) -> Item:
    kw.setdefault("quality", 2)
    it = Item(
        raw=bytearray(32), code=code, flags=1 << FLAG_IDENTIFIED, stats=stats, **kw
    )
    it.set_position(MODE_EQUIPPED, loc, 0, 0, 0)
    return it


def plus(stat: str, value: int) -> dict:
    return {"stat": stat, "value": value}


def set_piece(code: str, loc: int, set_id: int, bonus: int) -> Item:
    """A set item whose one partial-set list (+`bonus` Strength) is on with a second piece worn."""
    lst = [plus("strength", bonus)]
    return mini_item(
        code,
        loc,
        list(lst),
        quality=5,
        set_id=set_id,
        set_bonus_stats=[lst],
        set_bonus_slots=[0],
    )


class TestMercHave(unittest.TestCase):
    """merc_have counts the other worn items as the mercenary's sheet does (sheet.compute_merc)."""

    STATS = {"strength": 50, "dexterity": 40}

    def setUp(self) -> None:
        self.t = mini_tables()

    def have(
        self, others: list[Item], level: int = 1, tables: bool = True
    ) -> tuple[int, int]:
        """(Strength, Dexterity) with `others` worn; tables=False: merc_have's fallback without tables."""
        h = mercmod.merc_have(level, self.STATS, others, self.t if tables else None)
        return h["str"], h["dex"]

    def test_socketed_jewel_counts(self):
        hat = mini_item("hat", 1, [plus("dexterity", 3)])
        hat.children = [mini_item("jew", 0, [plus("strength", 9)])]
        self.assertEqual(self.have([hat]), (59, 43))
        # without tables: the plain stats only
        self.assertEqual(self.have([hat], tables=False), (50, 43))

    def test_per_level_strength_scales_with_the_level(self):
        hat = mini_item("hat", 1, [plus(PERLEVEL, 4)])  # +0.5 Strength per level
        for level, want in ((1, 50), (2, 51), (30, 65), (85, 92)):
            self.assertEqual(self.have([hat], level)[0], want, level)

    def test_lone_set_item_keeps_its_partial_list_off(self):
        self.assertEqual(self.have([set_piece("hat", 1, 0, 7)]), (50, 40))
        self.assertEqual(self.have([set_piece("hat", 1, 0, 7)], tables=False), (50, 40))
        self.assertEqual(
            self.have([set_piece("hat", 1, 0, 7), set_piece("top", 3, 1, 5)]), (62, 40)
        )

    def test_broken_or_unidentified_gives_nothing(self):
        broken = mini_item("hat", 1, [plus("strength", 10)], durability=(0, 20))
        unid = mini_item("hat", 1, [plus("strength", 10)])
        unid.flags = 0
        flagged = mini_item("hat", 1, [plus("strength", 10)])
        flagged.flags |= 1 << mercmod.FLAG_BROKEN
        # no durability at all (no max): not broken
        no_max = mini_item("hat", 1, [plus("strength", 10)], durability=(0, 0))
        for tables in (True, False):
            self.assertEqual(
                self.have([broken, unid, flagged], tables=tables), (50, 40)
            )
            self.assertEqual(self.have([no_max], tables=tables), (60, 40))
        self.assertTrue(mercmod._is_broken(broken))
        self.assertTrue(mercmod._is_broken(flagged))
        self.assertFalse(mercmod._is_broken(no_max))

    def test_check_item_counts_the_jewel_and_refuses_broken(self):
        top = mini_item("top", 3, [], durability=(20, 20))
        hat = mini_item("hat", 1, [])
        with self.assertRaisesRegex(
            mercmod.MercError, "needs strength 60; the mercenary has 50"
        ):
            mercmod.check_item(self.t, 2, 10, self.STATS, top, [hat])
        hat.children = [mini_item("jew", 0, [plus("strength", 10)])]
        self.assertEqual(mercmod.check_item(self.t, 2, 10, self.STATS, top, [hat]), 3)
        worn_out = dataclasses.replace(top, durability=(0, 20))
        with self.assertRaisesRegex(mercmod.MercError, "broken"):
            mercmod.check_item(self.t, 2, 10, self.STATS, worn_out, [hat])
        merc = {"act": 2, "level": 10, "stats": self.STATS}
        self.assertEqual(charview._merc_inactive(self.t, merc, [hat, top]), {})
        self.assertEqual(
            charview._merc_inactive(self.t, merc, [hat, worn_out]),
            {1: "the item is broken"},
        )

    def test_check_item_pairs_quiver_with_bow_and_rejects_crossbow(self):
        t = self.t
        t.type_equiv.update(
            {"bow": ("weap",), "xbow": ("weap",), "bowq": (), "xboq": ()}
        )
        t.type_row.update(
            {
                "bow": {"Code": "bow", "ItemType": "Bow", "Shoots": "bowq"},
                "xbow": {"Code": "xbow", "ItemType": "Crossbow", "Shoots": "xboq"},
                "bowq": {"Code": "bowq", "ItemType": "Arrows", "Quiver": "bow"},
                "xboq": {"Code": "xboq", "ItemType": "Bolts", "Quiver": "xbow"},
            }
        )
        for code, ty, kind, reqdex in (
            ("bow", "bow", "weapon", 50),
            ("xbo", "xbow", "weapon", 50),
            ("aqv", "bowq", "misc", 0),
        ):
            d = _base(code, ty)
            d.kind, d.reqdex, d.twohanded = kind, reqdex, (kind == "weapon")
            t.items[code] = d
        quiver = mini_item("aqv", mercmod.LEFT, [plus("dexterity", 15)])
        bow = mini_item("bow", 0, [])
        xbow = mini_item("xbo", 0, [])
        self_bow = mini_item("bow", 0, [plus("dexterity", 15)])
        self.assertEqual(
            mercmod.check_item(t, 1, 10, self.STATS, bow, [quiver]), mercmod.RIGHT
        )
        with self.assertRaisesRegex(
            mercmod.MercError, "needs dexterity 50; the mercenary has 40"
        ):
            mercmod.check_item(t, 1, 10, self.STATS, xbow, [quiver])
        with self.assertRaisesRegex(
            mercmod.MercError, "needs dexterity 50; the mercenary has 40"
        ):
            mercmod.check_item(t, 1, 10, self.STATS, self_bow, [])


if __name__ == "__main__":
    unittest.main()
