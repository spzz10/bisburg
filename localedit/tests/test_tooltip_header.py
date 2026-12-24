"""The tooltip header as the game draws it: weapon damage per way of using the weapon
(ethereal base x 5/4, enhanced damage truncated toward zero, flat damage, sockets counted in),
total defense beside the saved base, durability against its effective max (a Superior item's
69/69, not 69/60), no durability for an indestructible item, and BH's coloured stars."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace

from pd2save import armory, itemedit, sheet
from pd2save.bits import BitWriter, get_bits
from pd2save.items import FLAG_ETHEREAL, STAT_DURABILITY, Item, build_item, parse_item

# no test data: the fixture tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES
except unittest.SkipTest as e:
    TABLES, NO_DATA = None, str(e)
else:
    NO_DATA = ""

CHARACTER_JS = Path(__file__).resolve().parents[1] / "static" / "character.js"


# ------------------------------------------------------------- pure Python: stub tables


class StubTables:
    """The few lookups Item._header and sheet.weapon_damage / item_defense make."""

    def __init__(self, defs: dict, weapons: set):
        self.defs, self.weapons, self.gems = defs, weapons, {}

    def item(self, code):
        return self.defs.get(code.strip())

    def is_type(self, code, target):
        return target == "weap" and code.strip() in self.weapons

    def stat(self, sid):
        assert sid == STAT_DURABILITY
        return SimpleNamespace(sets={0: (9, 0, 0)})


def base(kind, lo=0, hi=0, lo2=0, hi2=0, mlo=0, mhi=0):
    return SimpleNamespace(
        kind=kind,
        mindam=lo,
        maxdam=hi,
        twohandmindam=lo2,
        twohandmaxdam=hi2,
        minmisdam=mlo,
        maxmisdam=mhi,
    )


def st(name: str, value: int) -> dict:
    return {"id": 0, "stat": name, "value": value}


STUB = StubTables(
    {
        "wpn": base("weapon", 10, 20, 30, 50, 7, 13),
        "dag": base("weapon", 2, 4),
        "arm": base("armor"),
        "jew": base("misc"),
    },
    {"wpn", "dag"},
)


def stub_item(code: str, stats=(), children=(), **kw) -> Item:
    return Item(
        raw=bytearray(),
        code=code,
        stats=list(stats),
        children=list(children),
        cols=0,
        **kw,
    )


def header(it: Item) -> dict:
    return it._header(STUB, STUB.item(it.code), it.tooltip_stats(STUB))


class StubHeader(unittest.TestCase):
    def test_ethereal_weapon_damage_with_enhanced_flat_and_a_socketed_jewel(self):
        both = [st("item_maxdamage_percent", 100), st("item_mindamage_percent", 100)]
        flat = [
            st(f"{p}{e}", v)
            for p in ("", "secondary_", "item_throw_")
            for e, v in (("mindamage", 3), ("maxdamage", 5))
        ]
        jewel = stub_item(
            "jew",
            [
                st("item_maxdamage_percent", 15),
                st("item_mindamage_percent", 15),
                st("maxdamage", 2),
            ],
        )
        it = stub_item("wpn", both + flat, [jewel], flags=1 << FLAG_ETHEREAL)
        # base x 5/4: 12-25, 37-62, 8-16; then + base x 115 / 100 truncated + the flat damage
        self.assertEqual(
            header(it)["damage"], {"one": [28, 60], "two": [82, 138], "throw": [20, 39]}
        )

    def test_damage_agrees_with_the_character_sheet(self):
        stats = [
            st("item_maxdamage_percent", 37),
            st("item_mindamage_percent", 37),
            st("mindamage", 4),
        ]
        it = stub_item(
            "wpn",
            stats + [st("maxdamage", 9), st("item_throw_maxdamage", 3)],
            flags=1 << FLAG_ETHEREAL,
        )
        want = sheet.weapon_damage(STUB, sheet.Worn(it, "right hand", "wpn"))
        got = header(it)["damage"]
        self.assertEqual(
            got,
            {
                "one": want["one_handed"],
                "two": want["two_handed"],
                "throw": want["throw"],
            },
        )

    def test_a_min_above_the_max_never_shows_an_inverted_range(self):
        it = stub_item("dag", [st("mindamage", 10)])
        self.assertEqual(header(it)["damage"], {"one": [12, 12]})

    def test_total_defense_beside_the_saved_base(self):
        jewel = stub_item("jew", [st("armorclass", 10)])
        it = stub_item("arm", [st("item_armor_percent", 50)], [jewel], defense=100)
        h = header(it)
        self.assertEqual(h["total_defense"], 160)
        self.assertEqual(it.defense, 100)
        want = sheet.item_defense(
            STUB, sheet.Worn(stub_item("arm", it.stats, defense=100), "torso", "arm")
        )
        self.assertEqual(
            want["total"] + 10, h["total_defense"]
        )  # the sheet's, plus the jewel's flat defense

    def test_enhanced_defense_truncates_toward_zero_and_no_change_gives_no_total(self):
        self.assertEqual(
            header(stub_item("arm", [st("item_armor_percent", -10)], defense=15))[
                "total_defense"
            ],
            14,
        )
        self.assertNotIn("total_defense", header(stub_item("arm", defense=15)))

    def test_durability_against_its_effective_max(self):
        it = stub_item(
            "arm",
            [st("item_maxdurability_percent", 15)],
            defense=1,
            durability=(69, 60),
        )
        self.assertEqual(header(it)["durability"], "69/69")
        self.assertEqual(it.durability, (69, 60))
        it = stub_item("arm", [st("maxdurability", 5)], defense=1, durability=(20, 20))
        self.assertEqual(header(it)["durability"], "20/25")
        it = stub_item(
            "arm",
            [st("item_maxdurability_percent", 200)],
            defense=1,
            durability=(250, 250),
        )
        self.assertEqual(
            header(it)["durability"], "250/511"
        )  # at most what the 9-bit field holds

    def test_indestructible(self):
        it = stub_item(
            "arm", [st("item_indesctructible", 1)], defense=1, durability=(30, 30)
        )
        self.assertTrue(header(it)["indestructible"])
        self.assertNotIn(
            "indestructible", header(stub_item("arm", defense=1, durability=(30, 30)))
        )


# ------------------------------------------------------------- tipBox, run by node

TIPBOX_HARNESS = r"""
const src = require("fs").readFileSync(process.argv[1], "utf8");
const a = src.indexOf("  function tipBox(");
const b = src.indexOf("\n  const tip = ", a);
const h = (tag, props, ...kids) => {
  const e = { tag, cls: (props || {}).class || "", text: (props || {}).text, kids: [] };
  e.append = (...more) => { e.kids.push(...more.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); };
  e.append(...kids);
  return e;
};
const txt = (n) => (typeof n === "object" ? (n.text === undefined ? "" : String(n.text)) + n.kids.map(txt).join("") : String(n));
const fmt = (n) => Number(n).toLocaleString("en-US");
const pic = () => null, names = (it) => [it.name, ""], qcls = () => "normal", persTitle = (it, t) => t;
const QLABEL = {}, inactiveWhy = () => "", size = () => [1, 1], clean = (s) => String(s);
const tipBox = eval(`(${src.slice(a, b).trim()})`);
const it = JSON.parse(process.argv[2]);
const box = tipBox(it, false);
const core = box.kids.find((k) => k.tag === "dl");
const lines = box.kids.find((k) => k.tag === "ul");
console.log(JSON.stringify({
  core: core ? core.kids.flat().reduce((o, k, i, all) => (k.tag === "dt" ? { ...o, [k.text]: txt(all[i + 1]) } : o), {}) : {},
  stars: lines ? lines.kids.map((li) => li.kids.filter((k) => typeof k === "object" && k.text === "*").map((k) => k.cls)) : [],
}));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TipBox(unittest.TestCase):
    def render(self, it: dict) -> dict:
        out = subprocess.run(
            [
                "node",
                "-e",
                TIPBOX_HARNESS,
                str(CHARACTER_JS),
                json.dumps({"name": "x", **it}),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        return json.loads(out.stdout)

    def test_total_defense_throw_damage_durability_and_stars(self):
        r = self.render(
            {
                "defense": 100,
                "total_defense": 1160,
                "defense_roll": {"range": "90-100"},
                "damage": {"one": [28, 60], "throw": [20, 39]},
                "durability": "30/30",
                "lines": ["+40% Enhanced Damage", "+10 to Strength"],
                "line_marks": [{"stars": [4, 1]}, None],
            }
        )
        self.assertEqual(r["core"]["Defense"], "1,160 (base 100 [90-100])")
        self.assertEqual(r["core"]["Throw damage"], "20–39")
        self.assertEqual(r["core"]["Durability"], "30/30")
        self.assertEqual(r["stars"], [["gc-4", "gc-1"], []])

    def test_plain_defense_and_no_durability_when_indestructible(self):
        r = self.render({"defense": 100, "durability": "30/30", "indestructible": True})
        self.assertEqual(r["core"], {"Defense": "100"})


# ------------------------------------------------------------- the real tables


def with_stats(it: Item, stats: dict[str, int]) -> Item:
    """`it` (plain, from build_item) saved with `stats` as its own list, read back."""
    at = itemedit.decode(it, TABLES).lists_at
    w = BitWriter()
    for pos in range(0, at, 32):
        n = min(32, at - pos)
        w.write(get_bits(it.raw, pos, n), n)
    armory._write_stats(
        w, TABLES, {(TABLES.stat(k).id, 0): v for k, v in stats.items()}
    )
    w.align()
    return parse_item(w.getvalue(), 0, TABLES)[0]


@unittest.skipIf(NO_DATA, NO_DATA)
class RealTables(unittest.TestCase):
    def test_ethereal_socketed_weapons_match_the_sheet(self):
        ed = {"item_maxdamage_percent": 180, "item_mindamage_percent": 180}
        flat = {
            "mindamage": 7,
            "maxdamage": 11,
            "secondary_mindamage": 7,
            "secondary_maxdamage": 11,
        }
        for code in ("7ja", "2hs"):
            it = with_stats(
                build_item(TABLES, code, sockets=2, ethereal=True), {**ed, **flat}
            )
            it.children = [
                build_item(TABLES, "r12"),
                build_item(TABLES, "r12"),
            ]  # Sol: Gems.txt min damage
            want = sheet.weapon_damage(TABLES, sheet.Worn(it, "right hand", code))
            got = it.describe(TABLES, rolls=False)["damage"]
            keys = {"one": "one_handed", "two": "two_handed", "throw": "throw"}
            self.assertEqual(
                got,
                {
                    k: [lo, max(hi, lo)]
                    for k, (lo, hi) in (
                        (k, want[v]) for k, v in keys.items() if v in want
                    )
                },
            )
            self.assertEqual(
                set(got), {"one", "throw"} if code == "7ja" else {"one", "two"}
            )

    def test_total_defense_matches_the_sheet_and_keeps_the_saved_defense(self):
        it = with_stats(
            build_item(TABLES, "uit"), {"item_armor_percent": 120, "armorclass": 35}
        )
        d = it.describe(TABLES, rolls=False)
        self.assertEqual(d["defense"], it.defense)
        self.assertEqual(
            d["total_defense"],
            sheet.item_defense(TABLES, sheet.Worn(it, "left hand", "uit"))["total"],
        )

    def test_durability_matches_the_editor_and_indestructible(self):
        it = with_stats(
            build_item(TABLES, "uit"),
            {"item_maxdurability_percent": 15, "maxdurability": 4},
        )
        saved = it.durability
        eff = itemedit._effective_maxdur(TABLES, itemedit.decode(it, TABLES))
        self.assertEqual(eff, saved[1] + saved[1] * 15 // 100 + 4)
        self.assertEqual(
            it.describe(TABLES, rolls=False)["durability"], f"{saved[0]}/{eff}"
        )
        self.assertEqual(it.durability, saved)
        it = with_stats(build_item(TABLES, "uit"), {"item_indesctructible": 1})
        self.assertTrue(it.describe(TABLES, rolls=False)["indestructible"])

    def test_corrupted_line_has_a_red_star(self):
        it = with_stats(
            build_item(TABLES, "2hs"),
            {
                "corrupted": 2,
                "item_mindamage_percent": 20,
                "item_maxdamage_percent": 20,
            },
        )
        marks = it.describe(TABLES, rolls=False).get("line_marks") or []
        self.assertIn([1], [m.get("stars") for m in marks if m])

    def test_item_lines_name_a_proc_skill_as_the_game_does(self):
        from localedit.tests import support

        if not support.BASE_STRINGS:
            self.skipTest("needs a whole table set (string.tbl)")
        self.assertEqual(TABLES.item_skill_name(442), "Amplify Damage")
        self.assertEqual(TABLES.skill_name(442), "AmpDmg Proc")


if __name__ == "__main__":
    unittest.main()
