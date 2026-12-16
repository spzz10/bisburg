"""Stats (8)'s Stash Gold is the gold PD2 loads for the character: its shared stash's (pd2_shared.stash, or
pd2_hc_shared.stash for a hardcore one, 0 with no such file), never the .d2s goldbank PD2 ignores (D598.1).
An unsaved stash gold or hardcore change shows on it at once, and its line lists where the number comes from."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from localedit import charview, rehearse
from pd2save.d2s import SharedStash
from pd2save.ops import HC_STASH_FILE

try:
    from localedit.tests.support import FIX, STASH, TABLES, Sandbox
except unittest.SkipTest as e:
    FIX, STASH, TABLES, Sandbox, NO_DATA = None, None, None, unittest.TestCase, str(e)
else:
    NO_DATA = ""

JS = Path(__file__).resolve().parents[1] / "static" / "character.js"


@unittest.skipIf(NO_DATA, NO_DATA)
class SheetStashGold(Sandbox):
    def stash(self, path: Path, gold: int) -> None:
        st = SharedStash.parse(STASH.read_bytes(), TABLES)
        st.gold = gold
        path.write_bytes(st.to_bytes())

    def bank(self) -> dict:
        return self.mgr.run("sheet", {"name": self.name})["advanced"]["goldbank"]

    def view_after(self, steps: list) -> dict:
        plan = rehearse.rehearse_steps(
            self.mgr,
            charview.check(steps),
            charview.describe,
            lambda sb: charview.view(sb, self.name, True),
        )
        self.assertIsNone(plan.failed, [a.question for a in plan.asks])
        return plan.view

    def test_the_softcore_shared_stash_gold_not_the_d2s_goldbank(self):
        self.assertEqual(self.char().get_stat("goldbank"), 0)
        self.stash(self.save / STASH.name, 1234567)
        self.assertEqual(
            self.bank(),
            {
                "value": 1234567,
                "label": "Stash gold",
                "sources": [
                    {
                        "from": f"shared stash ({STASH.name})",
                        "kind": "stash",
                        "value": 1234567,
                    }
                ],
            },
        )

    def test_a_hardcore_character_reads_the_hardcore_shared_stash(self):
        self.stash(self.save / STASH.name, 1234567)
        self.mgr.run("set_hardcore", {"name": self.name, "hardcore": True})
        b = self.bank()  # no pd2_hc_shared.stash yet: PD2 loads 0
        self.assertEqual((b["value"], b["label"], b["sources"]), (0, "Stash gold", []))
        self.stash(self.save / HC_STASH_FILE, 4321)
        b = self.bank()
        self.assertEqual(b["value"], 4321)
        self.assertEqual(
            b["sources"],
            [
                {
                    "from": f"hardcore shared stash ({HC_STASH_FILE})",
                    "kind": "stash",
                    "value": 4321,
                }
            ],
        )

    def test_an_online_character_never_shows_the_local_shared_stash_gold(self):
        self.stash(self.save / STASH.name, 987654)
        data = json.loads(
            (FIX / "armory" / "critBarb.json").read_text(encoding="utf-8")
        )
        b = self.mgr.run("review", {"armory": data})["sheet"]["advanced"]["goldbank"]
        self.assertNotEqual(b["value"], 987654)
        self.assertEqual(b["value"], 0)
        self.assertFalse(
            any(STASH.name in str(s.get("from")) for s in b.get("sources") or []), b
        )

    def test_an_unreadable_shared_stash_shows_0_and_does_not_break_the_sheet(self):
        (self.save / STASH.name).write_bytes(b"not a shared stash")
        b = self.bank()
        self.assertEqual((b["value"], b["label"], b["sources"]), (0, "Stash gold", []))

    def test_an_unsaved_stash_gold_edit_shows_before_saving(self):
        before = (self.save / STASH.name).read_bytes()
        v = self.view_after(
            [{"op": "set_gold", "args": {"name": self.name, "stash_gold": 2500000}}]
        )
        self.assertEqual(v["summary"]["stash_gold"], 2500000)
        self.assertEqual(
            v["sheet"]["character"]["advanced"]["goldbank"]["value"],
            v["summary"]["stash_gold"],
        )
        self.assertEqual(
            (self.save / STASH.name).read_bytes(), before
        )  # nothing written yet

    def test_an_unsaved_hardcore_switch_shows_the_hardcore_stash_gold(self):
        self.stash(self.save / STASH.name, 777)
        self.stash(self.save / HC_STASH_FILE, 4321)
        v = self.view_after(
            [{"op": "set_hardcore", "args": {"name": self.name, "hardcore": True}}]
        )
        self.assertEqual(v["summary"]["stash_gold"], 4321)
        self.assertEqual(
            v["sheet"]["character"]["advanced"]["goldbank"]["value"],
            v["summary"]["stash_gold"],
        )
        self.assertFalse(self.char().hardcore)  # nothing written yet


class StashGoldLine(unittest.TestCase):
    def test_the_stash_gold_line_lists_its_sources(self):
        js = JS.read_text(encoding="utf-8")
        self.assertRegex(
            js,
            re.escape(
                'bhLine([[4, "Stash Gold:"], [9, ` ${v("goldbank")}`]], src("goldbank"))'
            ),
        )


if __name__ == "__main__":
    unittest.main()
