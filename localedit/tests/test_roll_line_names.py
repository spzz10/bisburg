"""A roll of a stat that has no tooltip line of its own (The Rising Sun's maximum fire damage, a cold length, extra
durability, a socket roll) is named in Edit item and in the chat, not shown as its property code ("fire-max").
Only the label: the item's own tooltip, the rolls and their ranges stay."""

from __future__ import annotations

import random
import unittest
from unittest import mock

from localedit import engine
from localedit.resolve import Resolver
from pd2save import forge, tooltip

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, TABLES, Sandbox, base, text
except unittest.SkipTest as e:
    Sandbox, NO_DATA, BASE_STRINGS, TABLES = unittest.TestCase, str(e), False, None
else:
    NO_DATA = ""

WHO = "Ninety"
SUN, THUNDER, ETLICH, REAVER = 270, 246, 118, 298
# unique row -> {property code: the label with the roll's value as {}; None: the stat's own description}
NAMED = {
    SUN: {"fire-max": None},
    THUNDER: {"ltng-max": None},
    ETLICH: {"cold-max": None, "cold-len": "Cold Length {} frames"},
    REAVER: {"sock": "Sockets {}"},
    108: {"bloody": "Extra Blood {}"},  # Gorefoot
    99: {"dur": "+{} to Maximum Durability"},  # Steelclash
}
STATS = {
    "fire-max": "firemaxdam",
    "ltng-max": "lightmaxdam",
    "cold-max": "coldmaxdam",
}


def unique(row: int) -> dict:
    return {"quality": "unique", "id": row}


def label(code: str, value: int, plain: str | None) -> str:
    """The label a roll must have: `plain`, or what the tables say of its stat (raw names in the trimmed set)."""
    if plain:
        return plain.format(value)
    return tooltip.clean(
        tooltip.stat_line(TABLES, TABLES.stat(STATS[code]), value, None)
    )


def old_line(t, stats, level, code) -> str:
    """A roll's label as it was before: the tooltip lines, else the property code."""
    return "; ".join(tooltip.stat_lines(t, stats, level)) or code


@unittest.skipIf(NO_DATA, NO_DATA)
class RollLine(unittest.TestCase):
    def line(self, *stats: tuple, code="code") -> str:
        got = [
            {"id": TABLES.stat(n).id, "stat": n, "value": v, "param": None}
            for n, v in stats
        ]
        return tooltip.roll_line(TABLES, got, None, code)

    def test_a_poison_length(self):
        self.assertEqual(self.line(("poisonlength", 75)), "Poison Length 75 frames")

    def test_a_shown_stat_keeps_its_tooltip_line(self):
        stat = {"id": TABLES.stat("vitality").id, "value": 20, "param": None}
        self.assertEqual(
            self.line(("vitality", 20)),
            "; ".join(tooltip.stat_lines(TABLES, [stat])),
        )

    def test_the_code_when_nothing_names_it(self):
        self.assertEqual(self.line(), "code")
        self.assertEqual(self.line(("coldlength", 5), ("poisonlength", 5)), "code")


@unittest.skipIf(NO_DATA, NO_DATA)
class RollLineNames(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )

    def forged(self, spec: dict, name: str) -> dict:
        """The item, made in the inventory: {"owner", "key"} for an edit."""
        self.mgr.run("forge_item", {"owner": WHO, "spec": spec, "where": "inventory"})
        (hit,) = Resolver(self.mgr)._mine(WHO, name)
        return {"owner": WHO, "key": hit["key"]}

    def make(self, row: int) -> dict:
        return self.forged(unique(row), text(TABLES.uniques[row]["index"]))

    def preview(self, item: dict, **changes) -> dict:
        return self.mgr.run("item_edit_preview", {**item, "changes": changes})

    def fire(self, item_view: dict) -> list[str]:
        """The item's tooltip lines about fire damage."""
        return [
            x for x in map(tooltip.clean, item_view["lines"]) if "fire" in x.lower()
        ]

    def check(self, rolls: list[dict], names: dict, codes: set):
        for r in rolls:
            self.assertNotEqual(r["line"], r.get("property"))
        got = {r["property"]: r for r in rolls if r.get("property") in names}
        self.assertEqual(set(got), codes)
        for code, r in got.items():
            self.assertEqual(r["line"], label(code, r["value"], names[code]))

    def test_a_new_item(self):
        for row, names in NAMED.items():
            with self.subTest(row=row):
                pv = self.mgr.run("forge_preview", {"spec": unique(row)})
                self.check(pv["rolls"], names, set(names))

    def test_an_item_the_character_has(self):
        for row, names in NAMED.items():
            with self.subTest(row=row):
                pv = self.preview(self.make(row))
                # the editor does not list a unique's own socket roll
                self.check(pv["rolls"], names, set(names) - {"sock"})

    def test_a_socket_corruption_on_a_superior_base(self):
        spec = {
            "quality": "superior",
            "base": "uit",
            "id": forge.superior_rows(TABLES, "uit")[0],
        }
        item = self.forged(spec, base("uit"))
        cor, roll = next(
            (c, r)
            for c in self.preview(item)["options"]["corruptions"]
            if c.get("forgeable")
            for r in c.get("rolls") or []
            if r["line"].lower().startswith("sock")
        )
        for rolls in ({}, {roll["key"]: 3}):
            with self.subTest(rolls=rolls):
                pv = self.preview(
                    item, corrupt=cor["id"], **({"rolls": rolls} if rolls else {})
                )
                (got,) = [r for r in pv["rolls"] if r.get("property") == "sock"]
                self.assertEqual(
                    got["value"], rolls.get(roll["key"], roll["perfect_value"])
                )
                self.assertEqual(got["line"], f"Sockets {got['value']}")

    def test_the_tooltip_still_has_one_fire_damage_line(self):
        item = self.make(SUN)
        pv = self.preview(item)
        key = {r["property"]: r["key"] for r in pv["rolls"]}
        before = [x for x in self.fire(pv["before"]) if "124" in x]
        self.assertEqual(len(before), 1)
        self.assertIn("248", before[0])
        self.mgr.run(
            "item_edit", {**item, "changes": {"rolls": {key["fire-max"]: 220}}}
        )
        self.char(WHO)  # the file is clean
        (hit,) = Resolver(self.mgr)._mine(WHO, "the rising sun")
        after = self.preview({"owner": WHO, "key": hit["key"]})["before"]
        want = before[0].replace("248", "220")
        self.assertEqual([x for x in self.fire(after) if "124" in x], [want])
        self.assertEqual(
            [tooltip.clean(x) for x in after["lines"]],
            [
                want if tooltip.clean(x) == before[0] else tooltip.clean(x)
                for x in pv["before"]["lines"]
            ],
        )

    def test_only_the_label_differs_in_combined_edits(self):
        item = self.make(SUN)
        pv = self.preview(item)
        cor = next(
            c for c in pv["options"]["corruptions"] if c.get("forgeable") and c["rolls"]
        )
        key = {r["property"]: r["key"] for r in pv["rolls"]}
        for changes in (
            {"perfect": True, "corrupt": cor["id"]},
            {"reroll": True, "corrupt": cor["id"]},
            {"rolls": {key["fire-max"]: 210}, "corrupt": cor["id"]},
            {"reroll": [key["fire-min"]], "rolls": {key["fire-max"]: 210}},
        ):
            with self.subTest(changes=changes):
                random.seed(2244)
                new = self.preview(item, **changes)
                random.seed(2244)
                with mock.patch.object(tooltip, "roll_line", old_line):
                    old = self.preview(item, **changes)
                self.assertEqual(new["after"], old["after"])
                self.assertEqual(new["changes"], old["changes"])
                lines = {}
                for a, b in zip(new["rolls"], old["rolls"], strict=True):
                    a, b = dict(a), dict(b)
                    x, y = a.pop("line"), b.pop("line")
                    self.assertEqual(a, b)
                    if x != y:
                        lines[a["property"]] = (x, y)
                self.assertEqual(set(lines), {"fire-max"})
                self.assertEqual(lines["fire-max"][1], "fire-max")

    # ---------------------------------------------------------------- the chat
    def read(self, request: str, cmd: dict):
        rv = Resolver(self.mgr)
        return engine._read(rv, request, WHO, True, rv.characters(), [cmd], {}).result

    def set(self, item: str, stat: str, n: int):
        cmd = {"do": "edit", "item": item, "set": [{"stat": stat, "value": n}]}
        return self.read(f"set {stat} to {n} on my {item}", cmd)

    def changed(self, res, row: int) -> dict:
        """{property code: value} of a plan's one edit."""
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual([s.op for s in res.steps], ["item_edit"])
        rolls = self.mgr.run("forge_preview", {"spec": unique(row)})["rolls"]
        code = {r["key"]: r["property"] for r in rolls}
        return {code[k]: v for k, v in res.steps[0].args["changes"]["rolls"].items()}

    def test_chat_cold_length(self):
        self.make(ETLICH)
        res = self.set("the eye of etlich", "cold length", 100)
        self.assertEqual(self.changed(res, ETLICH), {"cold-len": 100})

    def test_chat_lists_a_socket_roll_by_name(self):
        res = self.read(
            "give me a tomb reaver with 10 dexterity",
            {"do": "give", "item": "tomb reaver"},
        )
        self.assertEqual(res.steps, [])
        self.assertIn("Sockets 3-5", res.asks[0].question)
        self.assertNotIn("sock (3 to 5)", res.asks[0].question)

    @unittest.skipUnless(BASE_STRINGS, "the trimmed tables have no English stat names")
    def test_chat_maximum_and_minimum_fire_damage(self):
        self.make(SUN)
        res = self.set("the rising sun", "max fire damage", 220)
        self.assertEqual(self.changed(res, SUN), {"fire-max": 220})
        self.assertIn("+248 to Maximum Fire Damage -> 220", res.steps[0].line)
        res = self.set("the rising sun", "minimum fire damage", 100)
        self.assertEqual(self.changed(res, SUN), {"fire-min": 100})

    @unittest.skipUnless(BASE_STRINGS, "the trimmed tables have no English stat names")
    def test_chat_asks_which_fire_damage(self):
        self.make(SUN)
        res = self.set("the rising sun", "fire damage", 220)
        self.assertEqual(res.steps, [])
        (ask,) = res.asks
        self.assertEqual(
            ask.choices, ["+124 to Minimum Fire Damage", "+248 to Maximum Fire Damage"]
        )
        res = Resolver(self.mgr).resolve(ask.picks[1]["commands"], WHO)
        self.assertEqual(self.changed(res, SUN), {"fire-max": 220})

    @unittest.skipUnless(BASE_STRINGS, "the trimmed tables have no English stat names")
    def test_chat_lightning_damage(self):
        self.make(THUNDER)
        res = self.set("thundergod's vigor", "lightning damage", 200)
        self.assertEqual(self.changed(res, THUNDER), {"ltng-max": 200})


if __name__ == "__main__":
    unittest.main()
