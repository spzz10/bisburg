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
from pd2save import forge, itemedit, tooltip
from pd2save.ops import Refused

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

    def test_item_options_all_upgrades_refused_returns_editor_with_reason(self):
        class _RefusedUpgradeMgr:
            tables = None

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                ch = args.get("changes") or {}
                if ch.get("upgrade") == "xui":
                    raise Refused(
                        "that upgrade cannot be applied: saved defense exceeds field width."
                    )
                if ch.get("upgrade") == "uui":
                    raise Refused("that upgrade cannot be applied: second tier.")
                return {
                    "options": {
                        "upgrades": [
                            {"base": "xui", "name": "Exceptional Armor"},
                            {"base": "uui", "name": "Elite Armor"},
                        ],
                        "corruptions": [_COR],
                        "sockets": {"changeable": True, "max": 4, "current": 0},
                        "needs_repair": True,
                        "needs_recharge": True,
                        "personalize": True,
                    },
                    "rolls": [
                        {
                            "key": "r1",
                            "list": "main",
                            "source": "affix",
                            "min": 10,
                            "max": 20,
                            "value": 15,
                            "perfect_value": 20,
                            "line": "+15 to Strength",
                            "editable": True,
                            "below_best": True,
                        }
                    ],
                    "before": {
                        "name": "Armor",
                        "where": "inventory",
                        "location": "inventory",
                    },
                }

        with mock.patch.object(charview, "_socket_choices", return_value={}):
            o = charview.item_options(_RefusedUpgradeMgr(), "Hero", "k1")
        self.assertEqual(o["upgrades"], [])
        self.assertEqual(
            o["upgrade_why"],
            "that upgrade cannot be applied: saved defense exceeds field width",
        )
        self.assertEqual([r["key"] for r in o["rolls"]], ["r1"])
        self.assertEqual([c["id"] for c in o["corruptions"]], [5])
        self.assertEqual(o["sockets"], {"changeable": True, "max": 4, "current": 0})
        self.assertTrue(o["repair"])
        self.assertTrue(o["recharge"])
        self.assertTrue(o["personalize"])

    def test_item_options_keeps_fitting_upgrade_tier_when_higher_tier_refused(self):
        class _PartialUpgradeMgr:
            tables = None

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                ch = args.get("changes") or {}
                if ch.get("upgrade") == "xui":
                    return {
                        "options": {
                            "sockets": {"changeable": True, "max": 3, "current": 0},
                            "corruptions": [_COR],
                        },
                        "rolls": [],
                    }
                if ch.get("upgrade") == "uui":
                    raise Refused(
                        "that upgrade cannot be applied: saved defense exceeds field width."
                    )
                return {
                    "options": {
                        "upgrades": [
                            {"base": "xui", "name": "Exceptional Armor"},
                            {"base": "uui", "name": "Elite Armor"},
                        ],
                        "corruptions": [_COR],
                    },
                    "rolls": [],
                    "before": {
                        "name": "Armor",
                        "where": "inventory",
                        "location": "inventory",
                    },
                }

        with mock.patch.object(charview, "_socket_choices", return_value={}):
            o = charview.item_options(_PartialUpgradeMgr(), "Hero", "k1")
        self.assertEqual([u["base"] for u in o["upgrades"]], ["xui"])
        self.assertEqual(o["upgrades"][0]["name"], "Exceptional Armor")
        self.assertIsNone(o["upgrade_why"])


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

    def test_combined_upgrade_roll_corrupt_succeeds_when_bare_upgrade_refused(self):
        upgraded_cor = {
            "id": 12,
            "forgeable": True,
            "chance": 5.0,
            "lines": ["+30% Enhanced Damage"],
            "rolls": [
                {
                    "key": "x1",
                    "min": 20,
                    "max": 30,
                    "perfect_value": 30,
                    "line": "+30% Enhanced Damage",
                }
            ],
        }
        full_changes = {
            "rolls": {"r1": 10, "x1": 25},
            "upgrade": "uui",
            "corrupt": 12,
        }

        class _CombinedMgr:
            tables = None

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                ch = args.get("changes") or {}
                if not ch:
                    return {
                        "options": {
                            "upgrades": [{"base": "uui", "name": "Sacred Armor"}],
                            "corruptions": [_COR],
                        },
                        "rolls": [],
                        "before": {"name": "Templar Coat", "where": "inventory"},
                    }
                if ch == {"upgrade": "uui"}:
                    raise Refused(
                        "that upgrade cannot be applied: saved defense exceeds field width."
                    )
                assert ch == full_changes, ch
                return {
                    "changes": full_changes,
                    "before": {"name": "Templar Coat", "where": "inventory"},
                    "after": {},
                    "rolls": [
                        {
                            "key": "r1",
                            "source": "affix",
                            "line": "+10% Enhanced Defense",
                        },
                        {
                            "key": "x1",
                            "source": "corruption",
                            "line": "+25% Enhanced Damage",
                        },
                    ],
                    "options": {"corruptions": [upgraded_cor]},
                }

        self.assertEqual(
            charview._edit_words(
                _CombinedMgr(),
                {"owner": "Hero", "key": "k1", "changes": full_changes},
            ),
            "Change Templar Coat (inventory of Hero): upgraded to Sacred Armor, "
            "corrupted: +25% Enhanced Damage, +10% Enhanced Defense",
        )

    def test_edit_words_prefers_preview_options_over_stale_was_options(self):
        was_cor = {
            "id": 5,
            "forgeable": True,
            "chance": 4.5,
            "lines": ["Cannot Be Frozen", "Requirements -30%"],
            "rolls": [],
        }
        pv_cor = {
            "id": 5,
            "forgeable": True,
            "chance": 4.5,
            "lines": ["Cannot Be Frozen", "Requirements -20%"],
            "rolls": [],
        }
        changes = {"corrupt": 5, "rolls": {"r1": 10}}

        class _UpdatedOptionsMgr:
            tables = None

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                if not args.get("changes"):
                    return {
                        "options": {"corruptions": [was_cor]},
                        "rolls": [],
                        "before": {"name": "Amulet", "where": "inventory"},
                    }
                return {
                    "changes": changes,
                    "before": {"name": "Amulet", "where": "inventory"},
                    "after": {},
                    "rolls": [
                        {
                            "key": "r1",
                            "source": "affix",
                            "line": "+10 to Strength",
                        }
                    ],
                    "options": {"corruptions": [pv_cor]},
                }

        self.assertEqual(
            charview._edit_words(
                _UpdatedOptionsMgr(),
                {"owner": "Hero", "key": "k1", "changes": changes},
            ),
            "Change Amulet (inventory of Hero): corrupted: Cannot Be Frozen; "
            "Requirements -20%, +10 to Strength",
        )

    def test_combined_upgrade_fallback_passes_pre_outcome_changes_and_handles_refused(
        self,
    ):
        upgraded_cor = {
            "id": 12,
            "forgeable": True,
            "chance": 5.0,
            "lines": ["+30% Enhanced Damage"],
            "rolls": [
                {
                    "key": "x1",
                    "min": 20,
                    "max": 30,
                    "perfect_value": 30,
                    "line": "+30% Enhanced Damage",
                }
            ],
        }
        full_changes = {
            "rolls": {"r1": 10, "def": 500, "dur": 40, "x1": 25},
            "ethereal": True,
            "upgrade": "uui",
            "corrupt": 12,
        }
        seen_fallback: list[dict] = []

        class _FallbackMgr:
            tables = None

            def __init__(self, refuse_fallback: bool) -> None:
                self.refuse_fallback = refuse_fallback

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                ch = args.get("changes") or {}
                if not ch:
                    return {
                        "options": {
                            "upgrades": [{"base": "uui", "name": "Sacred Armor"}],
                            "corruptions": [_COR],
                        },
                        "rolls": [],
                        "before": {"name": "Templar Coat", "where": "inventory"},
                    }
                if ch == full_changes:
                    # minimal preview double that omits options
                    return {
                        "changes": full_changes,
                        "before": {"name": "Templar Coat", "where": "inventory"},
                        "after": {},
                        "rolls": [
                            {
                                "key": "r1",
                                "source": "affix",
                                "line": "+10% Enhanced Defense",
                            },
                            {
                                "key": "x1",
                                "source": "corruption",
                                "line": "+25% Enhanced Damage",
                            },
                        ],
                    }
                seen_fallback.append(ch)
                if self.refuse_fallback:
                    raise Refused("fallback upgrade refused")
                return {"options": {"corruptions": [upgraded_cor]}}

        self.assertEqual(
            charview._edit_words(
                _FallbackMgr(refuse_fallback=False),
                {"owner": "Hero", "key": "k1", "changes": full_changes},
            ),
            "Change Templar Coat (inventory of Hero): upgraded to Sacred Armor, "
            "corrupted: +25% Enhanced Damage, +10% Enhanced Defense, ethereal",
        )
        self.assertEqual(
            seen_fallback,
            [{"upgrade": "uui", "ethereal": True, "rolls": {"r1": 10}}],
        )
        # even if the fallback upgrade preview raises Refused, _edit_words does not raise
        self.assertEqual(
            charview._edit_words(
                _FallbackMgr(refuse_fallback=True),
                {"owner": "Hero", "key": "k1", "changes": full_changes},
            ),
            "Change Templar Coat (inventory of Hero): upgraded to Sacred Armor, "
            "corrupted, +10% Enhanced Defense, ethereal",
        )


class _WidthTables:
    """Stand-in tables with distinct format-101 (cols=2) and format-104 (cols=0) save widths."""

    def __init__(self, runes: list[dict] | None = None) -> None:
        self.properties = {
            "hp": {"func1": "1", "stat1": "maxhp"},
            "fire-max": {"func1": "1", "stat1": "firemaxdam"},
            "vit": {"func1": "1", "stat1": "vitality"},
            "randclassskill": {
                "func1": "36",
                "stat1": "item_addclassskills",
                "val1": "2",
            },
            "randskill": {"func1": "12", "stat1": "item_singleskill"},
            "skill": {"func1": "22", "stat1": "item_singleskill"},
        }
        self.uniques = [{"prop1": "vit", "min1": "10", "max1": "20"}]
        self.sets: list[dict] = []
        self.runes = list(runes or [])
        self.magic_prefixes: list[dict] = []
        self.magic_suffixes: list[dict] = []
        self.type_row: dict = {}
        self.strings: dict[str, str] = {}
        self.gems: dict = {}
        self.skills = {
            10: {"skill": "SkillTen"},
            11: {"skill": "SkillEleven"},
            12: {"skill": "SkillTwelve"},
        }
        self._stats = [
            # cols=2: 9-bit add=32 (-32..479); cols=0: 12-bit add=500 (-500..3595)
            SimpleNamespace(
                id=7,
                name="maxhp",
                param_bits=0,
                sets={0: (12, 500, 0), 2: (9, 32, 0)},
            ),
            # cols=2: 10-bit add=0 (0..1023); cols=0: 14-bit add=0 (0..16383)
            SimpleNamespace(
                id=49,
                name="firemaxdam",
                param_bits=0,
                sets={0: (14, 0, 0), 2: (10, 0, 0)},
            ),
            # cols=2: 8-bit add=32 (-32..223); cols=0: 11-bit add=500 (-500..1547)
            SimpleNamespace(
                id=3,
                name="vitality",
                param_bits=0,
                sets={0: (11, 500, 0), 2: (8, 32, 0)},
            ),
            # cols=2: 3-bit add=0 (0..7); cols=0: 4-bit add=0 (0..15)
            SimpleNamespace(
                id=83,
                name="item_addclassskills",
                param_bits=3,
                sets={0: (4, 0, 3), 2: (3, 0, 3)},
            ),
            # cols=2: 3-bit add=0 (0..7); cols=0: 4-bit add=0 (0..15)
            SimpleNamespace(
                id=107,
                name="item_singleskill",
                param_bits=9,
                sets={0: (4, 0, 9), 2: (3, 0, 9)},
            ),
        ]

    def stat(self, k):
        if isinstance(k, int):
            return next((s for s in self._stats if s.id == k), None)
        return next((s for s in self._stats if s.name == k), None)

    def item(self, code):
        return None

    def item_name(self, code):
        return code

    def skill_name(self, sid: int) -> str:
        return (self.skills.get(sid) or {}).get("skill", "")

    def is_type(self, code, ty) -> bool:
        return code == "swd" and ty in ("swor", "weap")

    def runeword_save_id(self, row: dict) -> int:
        return 1


def _rw_row(
    name: str,
    runes: tuple[str, ...],
    props: list[tuple[str, str, str, str]],
) -> dict:
    row = {
        "Name": name,
        "Rune Name": name,
        "complete": "1",
        "itype1": "swor",
    }
    for i, rc in enumerate(runes, 1):
        row[f"Rune{i}"] = rc
    for i, (code, par, lo, hi) in enumerate(props, 1):
        row[f"T1Code{i}"] = code
        row[f"T1Param{i}"] = par
        row[f"T1Min{i}"] = lo
        row[f"T1Max{i}"] = hi
    return row


class SaveWidthFiltering(unittest.TestCase):
    def _sample_runes(self) -> list[dict]:
        return [
            _rw_row("Good Word", ("r01", "r02"), [("vit", "", "10", "20")]),
            _rw_row("Partial Roll", ("r01", "r03"), [("vit", "", "200", "250")]),
            _rw_row("Neg Life", ("r03", "r04"), [("hp", "", "-50", "-50")]),
            # duplicate runes after Neg Life: game always takes the first row (Neg Life),
            # so Shadowed must never be offered even when Neg Life is filtered out by cols=2
            _rw_row("Shadowed", ("r03", "r04"), [("vit", "", "5", "10")]),
            _rw_row("Big Fire", ("r05", "r06"), [("fire-max", "", "1250", "1250")]),
            _rw_row("Over Roll", ("r07", "r08"), [("vit", "", "250", "300")]),
            # choice roll 10..12 with p.perfect=12: lower choices (10, 11) fit cols=2,
            # but fixed +6 to skill 12 makes p.perfect=12 overflow 3-bit cols=2 (6+3=9>7)
            _rw_row(
                "Choice Over Perfect",
                ("r09", "r10"),
                [("skill", "12", "6", "6"), ("randskill", "3", "10", "12")],
            ),
            # same range with fixed +6 on skill 10 instead: p.perfect=12 fits cols=2
            _rw_row(
                "Choice Fits",
                ("r11", "r12"),
                [("skill", "10", "6", "6"), ("randskill", "3", "10", "12")],
            ),
        ]

    def test_runewords_filters_by_cols_and_does_not_fall_through_duplicate_runes(self):
        t = _WidthTables(self._sample_runes())
        names_cols2 = [r["name"] for r in charview._runewords(t, "swd", 4, cols=2)]
        names_cols0 = [r["name"] for r in charview._runewords(t, "swd", 4, cols=0)]
        names_none = [r["name"] for r in charview._runewords(t, "swd", 4)]

        self.assertEqual(names_cols2, ["Good Word", "Partial Roll", "Choice Fits"])
        self.assertEqual(
            names_cols0,
            [
                "Good Word",
                "Partial Roll",
                "Neg Life",
                "Big Fire",
                "Over Roll",
                "Choice Over Perfect",
                "Choice Fits",
            ],
        )
        self.assertEqual(names_none, names_cols0)

    def test_item_options_filters_runewords_by_item_cols_for_char_and_merc(self):
        t = _WidthTables(self._sample_runes())
        char_101 = SimpleNamespace(
            key="c101",
            dec=SimpleNamespace(
                code="swd", cols=2, ilvl=85, main=[], bonus=[], rw=None
            ),
        )
        char_104 = SimpleNamespace(
            key="c104",
            dec=SimpleNamespace(
                code="swd", cols=0, ilvl=85, main=[], bonus=[], rw=None
            ),
        )
        merc_101 = SimpleNamespace(
            key="m101",
            dec=SimpleNamespace(
                code="swd", cols=2, ilvl=85, main=[], bonus=[], rw=None
            ),
        )
        merc_104 = SimpleNamespace(
            key="m104",
            dec=SimpleNamespace(
                code="swd", cols=0, ilvl=85, main=[], bonus=[], rw=None
            ),
        )

        class _SocketMgr:
            tables = t

            def _owner(self, owner: str):
                obj = SimpleNamespace(
                    merc_items=SimpleNamespace(items=[merc_101, merc_104])
                )
                return None, obj, [char_101, char_104], None

            def _find(self, pool, key: str):
                for it in pool:
                    if it.key == key:
                        return it
                raise Refused(f"no item {key}")

            def run(self, cmd: str, args: dict) -> dict:
                if cmd == "items":
                    return {"items": []}
                assert cmd == "item_edit_preview", cmd
                return {
                    "key": args["key"],
                    "options": {
                        "sockets": {"changeable": True, "max": 4, "current": 4}
                    },
                    "rolls": [],
                    "before": {
                        "code": "swd",
                        "quality": "normal",
                        "runeword": False,
                        "socketed": [],
                        "location": "inventory",
                    },
                }

        mgr = _SocketMgr()
        with mock.patch.object(itemedit, "decode", side_effect=lambda it, tbl: it.dec):
            o_c101 = charview.item_options(mgr, "Hero", "c101", merc=False)
            o_c104 = charview.item_options(mgr, "Hero", "c104", merc=False)
            o_m101 = charview.item_options(mgr, "Hero", "m101", merc=True)
            o_m104 = charview.item_options(mgr, "Hero", "m104", merc=True)

        self.assertEqual(
            [r["name"] for r in o_c101["runewords"]],
            ["Good Word", "Partial Roll", "Choice Fits"],
        )
        self.assertEqual(
            [r["name"] for r in o_m101["runewords"]],
            ["Good Word", "Partial Roll", "Choice Fits"],
        )
        expected_104 = [
            "Good Word",
            "Partial Roll",
            "Neg Life",
            "Big Fire",
            "Over Roll",
            "Choice Over Perfect",
            "Choice Fits",
        ]
        self.assertEqual([r["name"] for r in o_c104["runewords"]], expected_104)
        self.assertEqual([r["name"] for r in o_m104["runewords"]], expected_104)

    def test_choice_options_and_item_options_omit_overflowing_choices(self):
        t = _WidthTables()
        # Direct _choice_options check for a func-12 random skill roll (+3 to skill 10..12)
        skill_prop = forge.Prop(t, "randskill", "3", 10, 12, "u2", "Test")
        skill_view = {
            "key": "u2",
            "property": "randskill",
            "choice": True,
            "min": 10,
            "max": 12,
        }
        # Skill 11 already has +6 in the same stat list; +3 -> 9 overflows 3-bit cols=2 (0..7)
        skill_held = {(107, 11): 6}
        dec_101 = SimpleNamespace(
            code="swd", cols=2, ilvl=85, main=[], bonus=[], rw=None
        )
        dec_104 = SimpleNamespace(
            code="swd", cols=0, ilvl=85, main=[], bonus=[], rw=None
        )
        opts_101 = charview._choice_options(
            t, skill_view, dec=dec_101, held=skill_held, prop=skill_prop, throw=True
        )
        opts_104 = charview._choice_options(
            t, skill_view, dec=dec_104, held=skill_held, prop=skill_prop, throw=True
        )
        self.assertEqual([o["value"] for o in opts_101], [10, 12])
        self.assertEqual([o["value"] for o in opts_104], [10, 11, 12])

        # Full item_options check for a func-36 random class skill roll (+2 to class 0..6):
        # main list has +6 to class 1 (another stat -> 6+2=8 overflows cols=2)
        # and +6 to class 2 (+4 from another stat + +2 from this roll's current value ->
        # subtracting roll.old leaves held=4, so 4+2=6 still fits cols=2).
        cls_prop = forge.Prop(t, "randclassskill", "", 0, 6, "u1", "Test")
        cls_roll = itemedit.Roll(
            key="u1",
            source="Test",
            prop=cls_prop,
            list="main",
            value=2,
            old={(83, 2): 2},
        )
        recs = [
            itemedit.Record([[83, 1, 6]]),
            itemedit.Record([[83, 2, 6]]),
        ]
        it_101 = SimpleNamespace(
            key="u101",
            dec=SimpleNamespace(
                code="swd", cols=2, ilvl=85, main=recs, bonus=[], rw=None
            ),
        )
        it_104 = SimpleNamespace(
            key="u104",
            dec=SimpleNamespace(
                code="swd", cols=0, ilvl=85, main=recs, bonus=[], rw=None
            ),
        )

        class _ChoiceMgr:
            tables = t

            def _owner(self, owner: str):
                obj = SimpleNamespace(merc_items=None)
                return None, obj, [it_101, it_104], None

            def _find(self, pool, key: str):
                for it in pool:
                    if it.key == key:
                        return it
                raise Refused(f"no item {key}")

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                return {
                    "key": args["key"],
                    "options": {},
                    "rolls": [
                        {
                            "key": "u1",
                            "list": "main",
                            "source": "Test",
                            "property": "randclassskill",
                            "min": 0,
                            "max": 6,
                            "value": 2,
                            "line": "+2 to Necromancer Skill Levels",
                            "editable": True,
                            "choice": True,
                        }
                    ],
                    "before": {"code": "swd", "location": "inventory"},
                }

        mgr = _ChoiceMgr()
        reading = itemedit.Reading(itemedit.Source({}), [cls_roll], 0)
        with (
            mock.patch.object(itemedit, "decode", side_effect=lambda it, tbl: it.dec),
            mock.patch.object(itemedit, "read_rolls", return_value=reading),
        ):
            o_101 = charview.item_options(mgr, "Hero", "u101")
            o_104 = charview.item_options(mgr, "Hero", "u104")

        self.assertEqual(
            [c["value"] for c in o_101["rolls"][0]["choices"]],
            [0, 2, 3, 4, 5, 6],
        )
        self.assertEqual(
            [c["value"] for c in o_104["rolls"][0]["choices"]],
            [0, 1, 2, 3, 4, 5, 6],
        )

    def test_item_options_omits_choice_roll_when_no_option_fits_cols(self):
        t = _WidthTables()
        # Every option in 10..12 adds +3 on top of held +6 -> 9 overflows 3-bit cols=2 (0..7)
        skill_prop = forge.Prop(t, "randskill", "3", 10, 12, "u2", "Test")
        skill_roll = itemedit.Roll(
            key="u2",
            source="Test",
            prop=skill_prop,
            list="main",
            value=11,
            old={(107, 11): 3},
        )
        recs = [
            itemedit.Record([[107, 10, 6]]),
            itemedit.Record([[107, 11, 9]]),  # 9 - 3 (roll.old) = 6 held
            itemedit.Record([[107, 12, 6]]),
        ]
        it_101 = SimpleNamespace(
            key="s101",
            dec=SimpleNamespace(
                code="swd", cols=2, ilvl=85, main=recs, bonus=[], rw=None
            ),
        )
        it_104 = SimpleNamespace(
            key="s104",
            dec=SimpleNamespace(
                code="swd", cols=0, ilvl=85, main=recs, bonus=[], rw=None
            ),
        )

        class _AllOverflowMgr:
            tables = t

            def _owner(self, owner: str):
                obj = SimpleNamespace(merc_items=None)
                return None, obj, [it_101, it_104], None

            def _find(self, pool, key: str):
                for it in pool:
                    if it.key == key:
                        return it
                raise Refused(f"no item {key}")

            def run(self, cmd: str, args: dict) -> dict:
                assert cmd == "item_edit_preview", cmd
                return {
                    "key": args["key"],
                    "options": {},
                    "rolls": [
                        {
                            "key": "u2",
                            "list": "main",
                            "source": "Test",
                            "property": "randskill",
                            "min": 10,
                            "max": 12,
                            "value": 11,
                            "line": "+3 to SkillEleven",
                            "editable": True,
                            "choice": True,
                        }
                    ],
                    "before": {"code": "swd", "location": "inventory"},
                }

        mgr = _AllOverflowMgr()
        reading = itemedit.Reading(itemedit.Source({}), [skill_roll], 0)
        with (
            mock.patch.object(itemedit, "decode", side_effect=lambda it, tbl: it.dec),
            mock.patch.object(itemedit, "read_rolls", return_value=reading),
        ):
            o_101 = charview.item_options(mgr, "Hero", "s101")
            o_104 = charview.item_options(mgr, "Hero", "s104")

        self.assertEqual(o_101["rolls"], [])
        self.assertEqual(
            [c["value"] for c in o_104["rolls"][0]["choices"]],
            [10, 11, 12],
        )


if __name__ == "__main__":
    unittest.main()
