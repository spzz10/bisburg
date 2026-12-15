"""Edit item's corruption and desecration rolls: each outcome roll carries the value its lines show (its perfect
roll, the better end: -30% of requirements -30..-20, Vitality -20 of a -30..-20 drawback) and its own line, so
the editor starts each input at that value and names the stat it sets, and the pending change says the
value actually rolled. Pure Python on small stand-in tables: no test data needed."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from localedit import charview
from localedit.resolve import _outcome_lines
from pd2save import forge, tooltip

_STATS = [
    "item_req_percent",
    "item_maxdamage_percent",
    "item_mindamage_percent",
    "vitality",
]


class _Tables:
    """The few tables `forge._outcome_view` reads: three properties and the rows that tell which way each is
    better (requirements are mostly negative, Vitality and enhanced damage mostly positive)."""

    def __init__(self) -> None:
        self.properties = {
            "ease": {"func1": "1", "stat1": "item_req_percent"},
            "dmg%": {"func1": "7"},
            "vit": {"func1": "1", "stat1": "vitality"},
        }
        self.uniques = [
            {"prop1": "ease", "min1": "-30", "max1": "-20"},
            {"prop1": "vit", "min1": "10", "max1": "20"},
            {"prop1": "dmg%", "min1": "20", "max1": "30"},
        ]
        self.sets, self.runes, self.magic_prefixes, self.magic_suffixes = [], [], [], []
        self.type_row: dict = {}
        self._stats = [
            SimpleNamespace(id=i, name=n, param_bits=0) for i, n in enumerate(_STATS)
        ]

    def stat(self, k):
        if isinstance(k, int):
            return self._stats[k]
        return next((s for s in self._stats if s.name == k), None)

    def item(self, code):
        return None

    def is_type(self, code, ty) -> bool:
        return False


def _stat_lines(t, stats, level=None) -> list[str]:
    by = {s["stat"]: s["value"] for s in stats}
    out = []
    if "item_req_percent" in by:
        out.append(f"Requirements {by['item_req_percent']:+d}%")
    if "item_maxdamage_percent" in by:
        out.append(f"+{by['item_maxdamage_percent']}% Enhanced Damage")
    if "vitality" in by:
        out.append(f"{by['vitality']:+d} to Vitality")
    return out


def _outcome(t: _Tables, *props: tuple) -> dict:
    shown = [
        forge.Prop(t, code, "", lo, hi, f"x{i}", "corruption")
        for i, (code, lo, hi) in enumerate(props, 1)
    ]
    with mock.patch.object(tooltip, "stat_lines", _stat_lines):
        return forge._outcome_view(t, {"code": "amu", "ilvl": 99}, shown)


class OutcomeView(unittest.TestCase):
    def test_perfect_value_is_the_better_end(self):
        t = _Tables()
        v = _outcome(t, ("ease", -30, -20), ("dmg%", 20, 30), ("vit", -30, -20))
        got = {r["key"]: r for r in v["rolls"]}
        # requirements: smaller is better; a Vitality drawback: larger is better
        self.assertEqual(got["x1"]["perfect_value"], -30)
        self.assertEqual(got["x2"]["perfect_value"], 30)
        self.assertEqual(got["x3"]["perfect_value"], -20)
        self.assertEqual((got["x1"]["min"], got["x1"]["max"]), (-30, -20))
        self.assertEqual(got["x1"]["line"], "Requirements -30%")
        self.assertEqual(got["x3"]["line"], "-20 to Vitality")
        self.assertIn("Requirements -30%", v["lines"])

    def test_resolve_replaces_the_perfect_value_of_a_drawback(self):
        t = _Tables()
        c = _outcome(t, ("vit", -30, -20), ("ease", -30, -20))
        self.assertEqual(
            _outcome_lines(c, {"x1": -25, "x2": -24}),
            "Requirements -24%; -25 to Vitality",
        )


class _Mgr:
    """item_edit_preview answers: the unchanged item (no `changes`), the change itself (`changes`)."""

    tables = None

    def __init__(self, options: dict, change: dict) -> None:
        self.options, self.change = options, change

    def run(self, cmd: str, args: dict) -> dict:
        assert cmd == "item_edit_preview", cmd
        if args.get("changes"):
            return dict(self.change, options=self.options)
        return {"options": self.options, "rolls": [], "before": self.change["before"]}


_COR = {
    "id": 5,
    "forgeable": True,
    "chance": 4.5,
    "lines": ["Cannot Be Frozen", "Requirements -30%"],
    "rolls": [
        {
            "key": "x2",
            "min": -30,
            "max": -20,
            "perfect_value": -30,
            "line": "ÿc3Requirements -30%",
        }
    ],
}
_DES = {
    "id": 9,
    "forgeable": True,
    "chance": 12.5,
    "lines": ["+30% Enhanced Damage"],
    "rolls": [
        {
            "key": "d1",
            "min": 20,
            "max": 30,
            "perfect_value": 30,
            "line": "+30% Enhanced Damage",
        }
    ],
}
# an uncorrupted amulet: pd2save lists its corruptions and its desecrations (it can be done in the same change)
_AMULET = {
    "corruptions": [_COR],
    "desecration": {"can": False, "why": "only a corrupted amulet is desecrated"},
    "desecrations": [_DES],
}


def _change(x2: int, d1: int | None = None) -> dict:
    ch = {"corrupt": 5, "rolls": {"x2": x2}}
    rolls = [
        {
            "key": "x2",
            "source": "corruption",
            "line": f"Requirements {x2:+d}%",
        }
    ]
    if d1 is not None:
        ch["desecrate"] = 9
        ch["rolls"]["d1"] = d1
        rolls.append(
            {"key": "d1", "source": "desecration", "line": f"+{d1}% Enhanced Damage"}
        )
    return {
        "changes": ch,
        "rolls": rolls,
        "before": {"name": "Amulet", "where": "inventory"},
        "after": {},
    }


class EditorOptions(unittest.TestCase):
    def test_item_options_keep_perfect_value_and_line(self):
        mgr = _Mgr(_AMULET, _change(-30))
        with mock.patch.object(charview, "_socket_choices", return_value={}):
            o = charview.item_options(mgr, "Hero", "k1")
        (c,) = o["corruptions"]
        self.assertEqual(
            c["rolls"],
            [
                {
                    "key": "x2",
                    "min": -30,
                    "max": -20,
                    "perfect_value": -30,
                    "line": "Requirements -30%",
                }
            ],
        )
        (d,) = o["desecrations"]
        self.assertEqual(d["rolls"][0]["perfect_value"], 30)
        self.assertEqual(d["rolls"][0]["line"], "+30% Enhanced Damage")
        self.assertTrue(o["desecration_after_corrupt"])


class PendingWords(unittest.TestCase):
    def words(self, change: dict) -> str:
        return charview._edit_words(
            _Mgr(_AMULET, change),
            {"owner": "Hero", "key": "k1", "changes": change["changes"]},
        )

    def test_default_perfect(self):
        self.assertEqual(
            self.words(_change(-30)),
            "Change Amulet (inventory of Hero): corrupted: Cannot Be Frozen; Requirements -30%",
        )

    def test_custom_roll_is_the_value_said(self):
        self.assertEqual(
            self.words(_change(-25)),
            "Change Amulet (inventory of Hero): corrupted: Cannot Be Frozen; Requirements -25%",
        )

    def test_corrupted_and_desecrated_in_one_change(self):
        self.assertEqual(
            self.words(_change(-25, 24)),
            "Change Amulet (inventory of Hero): corrupted: Cannot Be Frozen; Requirements -25%, "
            "desecrated: +24% Enhanced Damage",
        )
        self.assertEqual(
            self.words(_change(-30, 30)),
            "Change Amulet (inventory of Hero): corrupted: Cannot Be Frozen; Requirements -30%, "
            "desecrated: +30% Enhanced Damage",
        )

    def test_rolled_lines_keep_fixed_lines_and_split_multi_line_rolls(self):
        out = {
            "lines": ["Indestructible", "+30% Enhanced Damage", "+10 to Vitality"],
            "rolls": [
                {"key": "x1", "line": "+30% Enhanced Damage; +10 to Vitality"},
            ],
        }
        pv = {"x1": {"line": "+22% Enhanced Damage; +7 to Vitality"}}
        self.assertEqual(
            charview._rolled_outcome_lines(out, pv),
            ["Indestructible", "+22% Enhanced Damage", "+7 to Vitality"],
        )
        self.assertEqual(
            charview._rolled_outcome_lines(out, {}), out["lines"]
        )  # no roll in the preview: the outcome's own lines


if __name__ == "__main__":
    unittest.main()
