"""localedit (D-owner-2026-12-04-localedit): the grounding pass, the name catalog, the resolver and the
command list. No model is called: the model's part is graded by `python3 -m localedit.evals.run` by hand.

Names come from the tables in use (support.text / support.base), never from a spelling only the trimmed test
tables or only a whole table set has.
"""

from __future__ import annotations

import errno
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from localedit import catalog, commands, ground, prompt
from localedit import charview, rehearse
from localedit.charview import describe
from localedit.resolve import Resolver, merc_can_use
from pd2save import gamecheck, itemedit
from pd2save.bits import get_bits, set_bits
from pd2save.d2s import OFF_STATUS, Character, SharedStash, finalize
from pd2save.items import (FLAG_ETHEREAL, FLAG_IDENTIFIED, MODE_EQUIPPED, MODE_SOCKET, MODE_STORED, OFF_FLAGS, PAGE_INVENTORY,
                           ItemList, build_item, parse_item)
from pd2save.ops import MINMAX_MAX_STEPS, HC_STASH_FILE, PartlyWritten, Refused, SaveManager, item_key, item_keys

from . import support as names
from .support import SAVES, STASH, TABLES, Sandbox, assert_clean

CHARS = [{"name": "PaladinHammerdi", "class": "Paladin", "level": 75},
         {"name": "Phasinghydravid", "class": "Sorceress", "level": 96},
         {"name": "Bonelord", "class": "Necromancer", "level": 80}]
EVALS = Path(__file__).resolve().parents[1] / "evals"


def g(request: str, cmds: list[dict]) -> list[dict]:
    return ground.ground(request, cmds, CHARS)[0]


class Grounding(unittest.TestCase):
    def test_unsaid_optional_fields_are_dropped(self):
        out = g("set energy to 200", [{"do": "stats", "energy": 200, "add": True}])
        self.assertEqual(out, [{"do": "stats", "energy": 200}])
        out = g("give me an archon plate", [{"do": "give", "item": "archon plate", "sockets": 3, "ethereal": True,
                                             "where": "stash"}])
        self.assertEqual(out, [{"do": "give", "item": "archon plate"}])
        out = g("i want 1m gold", [{"do": "gold", "gold": 1000000, "stash_gold": 0}])
        self.assertEqual(out, [{"do": "gold", "gold": 1000000}])
        out = g("put cta on me", [{"do": "equip", "item": "cta", "base": "mage plate", "merc": True}])
        self.assertEqual(out, [{"do": "equip", "item": "cta"}])

    def test_said_fields_stay(self):
        out = g("a 4os eth thresher in my stash", [{"do": "give", "item": "thresher", "sockets": 4,
                                                    "ethereal": True, "where": "stash"}])
        self.assertEqual(out[0], {"do": "give", "item": "thresher", "sockets": 4, "ethereal": True, "where": "stash"})
        out = g("add 20 str", [{"do": "stats", "strength": 20, "add": True}])
        self.assertTrue(out[0]["add"])

    def test_item_not_in_the_request_becomes_a_question(self):
        out = g("give me something good", [{"do": "give", "item": "enigma"}])
        self.assertEqual(out[0]["do"], "ask")

    def test_character_from_the_request(self):
        out = g("give my sorc's merc an insight", [{"do": "equip", "item": "insight", "merc": True}])
        self.assertEqual(out[0]["character"], "Phasinghydravid")
        out = g("bump my necro to 85", [{"do": "level", "level": 85}])
        self.assertEqual(out[0]["character"], "Bonelord")
        out = g("level 90", [{"do": "level", "level": 90, "character": "Phasinghydravid"}])
        self.assertNotIn("character", out[0])

    def test_mercenary(self):
        self.assertTrue(g("put an eth reapers toll on my hireling",
                          [{"do": "equip", "item": "reapers toll", "ethereal": True}])[0]["merc"])
        self.assertEqual(g("merc needs insight", [{"do": "give", "item": "insight"}])[0],
                         {"do": "equip", "item": "insight", "merc": True})
        # a thing to keep for the mercenary later is still a give
        self.assertEqual(g("i need a 4 os eth thresher for my merc's insight later",
                           [{"do": "give", "item": "thresher", "sockets": 4, "ethereal": True}])[0]["do"], "give")
        self.assertFalse(g("minmax my gear but leave the merc alone", [{"do": "minmax"}])[0]["merc"])
        self.assertNotIn("merc", g("min max my gear", [{"do": "minmax", "merc": False}])[0])

    def test_count_and_ethereal_in_the_name(self):
        self.assertEqual(g("6 ohm runes in the stash", [{"do": "give", "item": "6 ohm runes", "where": "stash"}])[0],
                         {"do": "give", "item": "ohm runes", "where": "stash", "count": 6})
        self.assertTrue(g("equip an eth insight on the merc",
                          [{"do": "equip", "item": "eth insight", "merc": True}])[0]["ethereal"])

    def test_an_item_with_chosen_stats_stays_a_give_for_the_resolver_to_ask(self):
        self.assertEqual(g("make me an amulet with +3 to all skills", [{"do": "give", "item": "amulet"}]),
                         [{"do": "give", "item": "amulet"}])

    def test_give_and_wear_one_item(self):
        out = g("give me a shako and put it on", [{"do": "give", "item": "shako"}, {"do": "equip", "item": "shako"}])
        self.assertEqual(out, [{"do": "equip", "item": "shako"}])

    def test_gold_written_as_an_item(self):
        self.assertEqual(g("1m gold on Bonelord", [{"do": "give", "item": "gold", "count": 10}])[0],
                         {"do": "gold", "gold": 1000000, "character": "Bonelord"})
        self.assertEqual(ground.amount("set my stash gold to 2.5 million"), 2500000)
        self.assertEqual(ground.amount("300k"), 300000)

    def test_unlock_and_put_on(self):
        self.assertEqual(g("unlock nightmare and hell", [{"do": "unlock", "difficulty": "all"}])[0]["difficulty"],
                         "hell")
        self.assertEqual(g("throw a hoto on Phasinghydravid", [{"do": "give", "item": "hoto"}])[0]["do"], "equip")
        self.assertEqual(g("put a hoto in my stash", [{"do": "give", "item": "hoto", "where": "stash"}])[0]["do"],
                         "give")


class CommandList(unittest.TestCase):
    def test_prompt_examples_are_valid_commands(self):
        for q, cmds in prompt.EXAMPLES:
            for c in cmds:
                self.assertIsNone(commands.check(c), q)

    def test_eval_expectations_are_valid_commands(self):
        for f in sorted(EVALS.glob("*.jsonl")):
            for line in f.read_text().splitlines():
                case = json.loads(line)
                if case["expect"] != "ask":
                    for c in case["expect"]:
                        self.assertIsNone(commands.check(c), f"{f.name} {case['id']}")

    def test_check_catches_what_the_grammar_forbids(self):
        self.assertIsNotNone(commands.check({"do": "level", "level": 120}))
        self.assertIsNotNone(commands.check({"do": "give"}))
        self.assertIsNotNone(commands.check({"do": "give", "item": "x", "colour": "red"}))
        self.assertIsNotNone(commands.check({"do": "delete_everything"}))

    def test_messages_hold_the_characters(self):
        m = prompt.messages("level 99", CHARS, "Bonelord")
        self.assertIn("Bonelord (level 80 Necromancer)", m[0]["content"])
        self.assertEqual(m[-1], {"role": "user", "content": "level 99"})


class Catalog(unittest.TestCase):
    cat = catalog.Catalog(TABLES)

    def test_runes_bases_and_uniques(self):
        ber = names.base("r30")
        self.assertEqual(self.cat.find(ber).entry.code, "r30")
        self.assertEqual(self.cat.find(ber + "s").entry.code, "r30")          # a plural is a count
        shako = names.text("Harlequin Crest")
        e = self.cat.find(shako).entry
        self.assertEqual((e.kind, e.code), ("unique", "uap"))
        self.assertEqual(self.cat.find("shako").entry, e)                     # a player's short name
        self.assertEqual(self.cat.find("enigma").entry.kind, "runeword")

    def test_aliases_name_real_entries(self):
        if not names.BASE_STRINGS:
            self.skipTest("the fixture lacks the base game's strings (D434.1)")
        missing = [k for k, v in catalog.ALIASES.items() if catalog.fold(v) not in self.cat.by_name]
        self.assertEqual(missing, [])

    def test_unknown_and_close(self):
        self.assertFalse(self.cat.find("zzqqx").ok)
        self.assertEqual(self.cat.find("shaco").entry, self.cat.find("shako").entry)

    def test_characters(self):
        self.assertEqual(catalog.character("my sorc", CHARS), "Phasinghydravid")
        self.assertEqual(catalog.character("phasing", CHARS), "Phasinghydravid")
        self.assertIsNone(catalog.character("barb", CHARS))


class Resolving(Sandbox):
    def setUp(self):
        super().setUp()
        self.rv = Resolver(self.mgr)

    def run_all(self, cmds):
        res = self.rv.resolve(cmds, self.name)
        self.assertEqual([a.question for a in res.asks], [])
        for s in res.steps:
            self.mgr.run(s.op, s.args)
        return res

    def test_level_and_plain_items(self):
        res = self.run_all([{"do": "level", "level": 60}, {"do": "give", "item": names.base("r30"), "count": 2}])
        self.assertEqual([s.op for s in res.steps], ["set_level", "item_add"])
        ch = self.char()
        self.assertEqual(ch.level, 60)
        self.assertEqual(sum(1 for i in ch.items.items if i.code.strip() == "r30"), 2)

    def test_unique_and_runeword_are_forged(self):
        res = self.run_all([{"do": "give", "item": "shako"},
                            {"do": "give", "item": "enigma", "base": names.base("xtp")}])
        self.assertEqual([s.op for s in res.steps], ["forge_item", "forge_item"])
        self.assertEqual(res.steps[1].args["spec"]["base"], "xtp")
        self.char()

    def test_class_only_runeword_falls_back_to_best_base_for_any_class(self):
        res = self.rv.resolve([{"do": "give", "item": "chaos"}], "Phasinghydravid")
        self.assertEqual(res.asks, [])
        self.assertEqual([s.op for s in res.steps], ["forge_item"])
        self.assertEqual(res.steps[0].args["spec"]["base"], "7xf")
        self.mgr.run(res.steps[0].op, res.steps[0].args)
        self.char("Phasinghydravid")

    def test_runeword_spec_with_base_code(self):
        spirit = self.rv.cat.find("spirit", ("runeword",)).entry
        spec, label = self.rv._runeword_spec(spirit, None, "Paladin", None, None, 200, base_code="uit")
        self.assertEqual(spec["base"], "uit")
        self.assertEqual(label, "Spirit (Monarch)")
        enigma = self.rv.cat.find("enigma", ("runeword",)).entry
        asked = self.rv._runeword_spec(enigma, None, "Paladin", None, None, 200, base_code="uit")
        self.assertTrue(hasattr(asked, "question") and "cannot be made" in asked.question)

    def test_unknown_names_ask(self):
        res = self.rv.resolve([{"do": "give", "item": "zzqqx"}], self.name)
        self.assertEqual(res.steps, [])
        self.assertEqual(len(res.asks), 1)
        res = self.rv.resolve([{"do": "level", "level": 50, "character": "Nobodyhere"}], self.name)
        self.assertTrue(res.asks and res.asks[0].choices)

    def test_remove_one_of_several_alike(self):
        self.run_all([{"do": "give", "item": names.base("r30"), "count": 3}])
        res = self.run_all([{"do": "remove", "item": names.base("r30")}])
        self.assertEqual([s.op for s in res.steps], ["item_remove"])
        self.assertEqual(sum(1 for i in self.char().items.items if i.code.strip() == "r30"), 2)

    def test_written_files_reparse(self):
        self.run_all([{"do": "stats", "strength": 10, "add": True}, {"do": "gold", "gold": 1000}])
        assert_clean(self, self.save / f"{self.name}.d2s")

    def cubes(self, name):
        return [i for i in self.char(name).items.items if i.code.strip() == "box"]

    def test_horadric_cube_item_add(self):
        self.assertEqual(self.cubes(self.name), [])
        self.mgr.run("item_add", {"owner": self.name, "code": "box"})
        got = self.cubes(self.name)
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0].raw), len(self.cubes("PaladinHammerdi")[0].raw))
        with self.assertRaisesRegex(Refused, "already has a Horadric Cube"):
            self.mgr.run("item_add", {"owner": self.name, "code": "box"})
        with self.assertRaisesRegex(Refused, "not into a shared stash"):
            self.mgr.run("item_add", {"owner": "shared", "code": "box", "where": "shared:1"})
        with self.assertRaisesRegex(Refused, "only one Horadric Cube"):
            self.mgr.run("item_add", {"owner": "PaladinHammerdi", "code": "box", "count": 3})
        with self.assertRaisesRegex(Refused, "quest items are not created"):
            self.mgr.run("item_add", {"owner": self.name, "code": "hst"})

    def test_horadric_cube_does_not_go_in_the_cube(self):
        p = self.save / f"{self.name}.d2s"
        before = p.read_bytes()
        with self.assertRaisesRegex(Refused, "does not go inside the cube"):
            self.mgr.run("item_add", {"owner": self.name, "code": "box", "where": "cube"})
        self.assertEqual(p.read_bytes(), before)

    def test_new_character_gets_a_horadric_cube_from_act_two(self):
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(names.EEEEE.read_bytes())
        res = self.mgr.run("new_character", {"name": "Cubeholder", "char_class": "Paladin", "level": 90})
        self.assertEqual(res["cube"], "inventory")
        got = self.cubes("Cubeholder")
        self.assertEqual([(i.mode, i.page) for i in got], [(0, 1)])
        res = self.mgr.run("new_character", {"name": "Freshone", "char_class": "Paladin", "level": 1})
        self.assertIsNone(res["cube"])
        self.assertEqual(self.cubes("Freshone"), [])

    def test_armory_import_gets_a_horadric_cube(self):
        import base64
        from .support import FIX
        data = json.loads((FIX / "armory" / "critBarb.json").read_text(encoding="utf-8"))
        pv = self.mgr.run("import_preview", {"armory": data})
        res = self.mgr.run("import_character", {"armory": data, "name": pv["name"]})
        self.assertEqual(base64.b64decode(pv["d2s"]), (self.save / f"{pv['name']}.d2s").read_bytes())
        self.assertEqual(len(self.cubes(pv["name"])), 1)
        note = [n for n in res["notes"] if n.startswith("A Horadric Cube is added to the ")]
        self.assertEqual(len(note), 1, res["notes"])


class MercBases(unittest.TestCase):
    def test_act2_mercenary_takes_polearms_not_hammers(self):
        self.assertTrue(merc_can_use(TABLES, 2, "7wc"))    # Giant Thresher (polearm)
        self.assertFalse(merc_can_use(TABLES, 2, "7m7"))   # Thunder Maul (hammer)
        self.assertTrue(merc_can_use(TABLES, 2, "uap"))    # a helm: every mercenary wears one


class ArmoryMagicAffixes(unittest.TestCase):
    def test_off_level_row_must_still_fit_the_base(self):
        from pd2save.armory import _affix_names, _magic_row
        rows = _affix_names(TABLES, True)["of Health"]   # 115: damage reduced by 1, affix level 7-47, no jewels
        self.assertIn(115, rows)
        for code, want in (("jew", 0), ("amu", 115)):   # item level 99: past 115's level window on both
            got = _magic_row(TABLES, True, rows, code, 99, {(34, 0): 1}, TABLES.item(code), False, set(), {})
            self.assertEqual(got, want, code)

    def test_affix_named_by_its_table_key_is_kept(self):
        # The armory names a magic affix by its Name key; an installed expansionstring.tbl shows some
        # keys as other text ("of Substinence" as "of Sustenance"), which tables_s14 does not have.
        import copy
        import random
        from pd2save import armory
        from pd2save.tables import CLASS_CODES
        from .support import FIX
        t = copy.copy(TABLES)
        t.strings = dict(TABLES.strings, **{"of Substinence": "of Sustenance", "Nature's": "Natural"})
        t.__dict__.pop("_armory_affix_names", None)
        sufs = armory._affix_names(t, True)
        self.assertIsNot(t.__dict__["_armory_affix_names"], TABLES.__dict__.get("_armory_affix_names"))
        self.assertTrue(sufs["of Substinence"])
        self.assertTrue(set(sufs["of Substinence"]) <= set(sufs["of Sustenance"]))
        self.assertTrue(armory._affix_names(t, False)["Nature's"])
        data = json.loads((FIX / "armory" / "PRIMA.json").read_text(encoding="utf-8"))   # an Assassin
        a = next(i for i in data["items"] if i.get("name") == "Entrapping Grand Charm of Substinence")
        ctx = armory.Ctx(t, random.Random(1), data["character"]["level"], CLASS_CODES[6])
        item = armory.build(ctx, a, "x")
        self.assertNotEqual(item.magic_suffix, 0)
        self.assertTrue(item.describe(t)["name"].endswith("of Sustenance"))
        self.assertEqual(item.requirements(t, 6)["level"], a["requirements"]["level"])
        self.assertEqual(a["requirements"]["level"], 53)
        self.assertEqual(ctx.changed, [])


if __name__ == "__main__":
    unittest.main()


class LocalPage(Sandbox):
    """The editor's local page (D-owner-2026-12-04-localedit.10): only this PC's browser, with the page's token."""

    def setUp(self):
        super().setUp()
        import threading
        from http.server import ThreadingHTTPServer
        from localedit import app as appmod
        self.app = appmod.App(port=0, save_dir=str(self.save), data_dir=str(self.tmp / "editor"),
                              model_url="http://127.0.0.1:9")
        self.app.mgr = self.mgr                       # the fixture's tables, not an install's
        self.app.problem = ""
        self.app.warm()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), appmod.make_handler(self.app))
        self.app.port = self.srv.server_address[1]
        # a short poll: tearDown's shutdown() waits up to one poll per test (0.5 s by default)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.app.trial.close()
        super().tearDown()

    def req(self, path, body=None, token=True, host=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.app.port}", "Content-Type": "application/json"}
        if token:
            h["X-Token"] = self.app.token
        c.request("GET" if body is None else "POST", path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        return r.status, r.read()

    def test_token_and_host_are_required(self):
        self.assertEqual(self.req("/api/state", token=False)[0], 403)
        self.assertEqual(self.req("/api/plan", {"text": "level 99"}, token=False)[0], 403)
        self.assertEqual(self.req("/api/state", host="evil.example:80")[0], 403)
        self.assertEqual(self.req("/", host="evil.example:80")[0], 403)
        st, body = self.req("/", token=False)
        self.assertEqual(st, 200)
        self.assertIn(self.app.token.encode(), body)
        st, body = self.req("/api/state")
        self.assertEqual(st, 200)
        self.assertIn(self.name, [c["name"] for c in json.loads(body)["characters"]])

    def test_apply_then_undo_puts_the_file_back(self):
        before = (self.save / f"{self.name}.d2s").read_bytes()
        res = self.app.rv.resolve([{"do": "level", "level": 70}, {"do": "gold", "gold": 1234}], self.name)
        self.app.plans = {"p1": {"steps": res.steps, "time": 0}}
        out = json.loads(self.req("/api/apply", {"id": "p1"})[1])
        self.assertEqual(len(out["done"]), 2)
        self.assertEqual(self.char().level, 70)
        self.assertEqual(json.loads(self.req("/api/apply", {"id": "p1"})[1])["error"][:4], "That")   # once only
        out = json.loads(self.req("/api/undo", {})[1])
        self.assertEqual(out["files"], [self.name])
        self.assertEqual((self.save / f"{self.name}.d2s").read_bytes(), before)

    def test_a_running_game_stops_the_write(self):
        res = self.app.rv.resolve([{"do": "level", "level": 70}], self.name)
        self.app.plans = {"p2": {"steps": res.steps, "time": 0}}
        self.running = True
        out = json.loads(self.req("/api/apply", {"id": "p2"})[1])
        self.assertIn("Diablo II is running", out["error"])
        self.assertEqual(out["done"], [])

    def _applied_then(self):
        """The file's bytes before a level change; the change is applied through the page."""
        f = self.save / f"{self.name}.d2s"
        before = f.read_bytes()
        res = self.app.rv.resolve([{"do": "level", "level": 70}], self.name)
        self.app.plans = {"pb": {"steps": res.steps, "time": 0}}
        self.assertEqual(len(json.loads(self.req("/api/apply", {"id": "pb"})[1])["done"]), 1)
        return f, before

    def test_a_save_that_does_not_open_can_still_be_put_back(self):
        f, before = self._applied_then()
        f.write_bytes(f.read_bytes()[:200])
        rows = json.loads(self.req("/api/state")[1])["characters"]
        row = next(c for c in rows if c["name"] == self.name)
        self.assertIs(row["editable"], False)
        self.assertIs(row["backups"], True)
        bk = json.loads(self.req("/api/backups", {"name": self.name})[1])["backups"]
        self.assertGreaterEqual(len(bk), 1)
        out = json.loads(self.req("/api/restore", {"name": self.name, "id": bk[0]["id"], "force": True})[1])
        self.assertIn("done", out)
        self.assertEqual(f.read_bytes(), before)

    def test_a_renamed_save_offers_no_backups(self):
        (self.save / "Other.d2s").write_bytes((self.save / f"{self.name}.d2s").read_bytes())
        rows = json.loads(self.req("/api/state")[1])["characters"]
        row = next(c for c in rows if "file is 'Other'" in (c.get("detail") or ""))   # listed under the name inside it
        self.assertIs(row["editable"], False)
        self.assertIs(row["backups"], False)
        self.assertEqual((row["file"], row["rename"]), ("Other.d2s", "Other"))

    def test_a_renamed_save_takes_its_file_name_in_one_press(self):
        orig = (self.save / f"{self.name}.d2s").read_bytes()
        (self.save / "Other.d2s").write_bytes(orig)
        st = json.loads(self.req("/api/state")[1])
        row = next(c for c in st["characters"] if c.get("file") == "Other.d2s")
        self.assertEqual((row["editable"], row["backups"], row["rename"]), (False, False, "Other"))
        r = json.loads(self.req("/api/take_file_name", {"file": "Other.d2s"})[1])
        self.assertIn("done", r, r)
        self.assertEqual(self.char("Other").name, "Other")
        self.assertEqual((self.save / f"{self.name}.d2s").read_bytes(), orig)
        st = json.loads(self.req("/api/state")[1])
        self.assertIn("Other", [c["name"] for c in st["characters"] if c["editable"]])
        self.assertIs(st["can_undo"], False)
        bk = self.mgr.run("backups", {"name": "Other"})["backups"]
        self.assertFalse([b for b in bk if b["op"] == "take_file_name"])

    def test_a_file_name_the_game_does_not_allow_or_a_bad_file_writes_nothing(self):
        orig = (self.save / f"{self.name}.d2s").read_bytes()
        bad = self.save / "Other-x2.d2s"
        bad.write_bytes(orig)
        row = next(c for c in json.loads(self.req("/api/state")[1])["characters"] if c.get("file") == bad.name)
        self.assertNotIn("rename", row)
        r = json.loads(self.req("/api/take_file_name", {"file": bad.name})[1])
        self.assertIn("not a name the game allows", r.get("error", ""), r)
        self.assertEqual(bad.read_bytes(), orig)
        (self.save / "Other.d2s").write_bytes(orig)
        for f in ("../Other.d2s", "Gone.d2s", f"{self.name}.d2s"):
            self.assertIn("error", json.loads(self.req("/api/take_file_name", {"file": f})[1]), f)
        self.running = True
        self.assertTrue(json.loads(self.req("/api/take_file_name", {"file": "Other.d2s"})[1]).get("game_running"))
        self.assertEqual([(self.save / f).read_bytes() for f in ("Other.d2s", f"{self.name}.d2s")], [orig, orig])
        self.assertFalse(self.mgr.backup_dir.exists() and any(self.mgr.backup_dir.iterdir()))

    def test_copy_character_makes_a_new_save_with_new_item_ids(self):
        src = "PaladinHammerdi"
        orig = (self.save / f"{src}.d2s").read_bytes()
        body = {"name": src, "new_name": " Other "}
        r = json.loads(self.req("/api/copy_character", body)[1])
        self.assertEqual(r.get("name"), "Other", r)
        a, b = self.char(src), self.char("Other")
        self.assertEqual(b.name, "Other")
        self.assertEqual(b.level, a.level)
        self.assertEqual(len(b.items.items), len(a.items.items))

        def ids(items):  # the items _new_guid gives a new id
            keep = [
                it for it in items if not (it.compact or it.flag(16) or it.flag(25))
            ]
            return [get_bits(it.raw, 111, 32) for it in keep]

        for x, y in ((a.items, b.items), (a.merc_items, b.merc_items)):
            self.assertTrue(ids(x.items))
            self.assertFalse([i for i, j in zip(ids(x.items), ids(y.items)) if i == j])
        # no corpse and no golem: the empty corpse block, golem section and PD2 tail are kept byte for byte
        self.assertEqual((a.corpse_heads, a.golem), ([], False))
        self.assertEqual(b.after_items[: b.corpse_end], b"JM\x00\x00")
        self.assertEqual(
            b.after_items[b.merc_span[1] :], a.after_items[a.merc_span[1] :]
        )
        self.assertEqual((self.save / f"{src}.d2s").read_bytes(), orig)
        st = json.loads(self.req("/api/state")[1])
        self.assertIn("Other", [c["name"] for c in st["characters"] if c["editable"]])
        self.assertEqual((st["can_undo"], st["selected"]), (False, "Other"))

    def test_copy_character_gives_corpse_golem_and_jewel_items_new_ids(self):
        src = "PaladinHammerdi"
        path = self.save / f"{src}.d2s"
        a = self.char(src)
        runes = next(it for it in a.items.items if it.children)  # compact runes in it
        plain = next(it for it in a.items.items if not (it.compact or it.children))
        jewels = next(  # a full item holding full (non-compact) jewels
            it
            for it in self.char("Phasinghydravid").items.items
            if any(not c.compact for c in it.children)
        )
        old, ce, kf = a.after_items, a.corpse_end, a.merc_span[1]
        self.assertEqual((old[:ce], old[kf : kf + 3]), (b"JM\x00\x00", b"kf\x00"))
        heads = (bytes(4) + bytes([7]) + bytes(7), bytes(4) + bytes([9]) + bytes(7))
        corpses = (
            b"JM\x02\x00"
            + heads[0]
            + ItemList(b"JM", [runes]).to_bytes()
            + heads[1]
            + ItemList(b"JM", [plain, jewels]).to_bytes()
        )
        tail = corpses + old[ce:kf] + b"kf\x01" + jewels.to_bytes() + old[kf + 3 :]
        data = path.read_bytes()
        path.write_bytes(finalize(bytearray(data[: len(data) - len(old)] + tail)))
        a = self.char(src)
        self.assertEqual((a.corpse_heads, a.golem), (list(heads), True))
        orig = path.read_bytes()

        self.mgr.run("clone", {"name": src, "new_name": "Other"})
        b = self.char("Other")
        self.assertEqual(path.read_bytes(), orig)
        self.assertEqual(
            (b.corpse_end, b.merc_span, b.pd_tail, b.corpse_heads, b.golem),
            (a.corpse_end, a.merc_span, a.pd_tail, a.corpse_heads, a.golem),
        )
        ga, _ = parse_item(a.after_items, a.merc_span[1] + 3, TABLES)
        gb, _ = parse_item(b.after_items, b.merc_span[1] + 3, TABLES)

        def pairs(x, y):  # an item and its copy, then their socketed children
            self.assertEqual((x.code, len(x.children)), (y.code, len(y.children)))
            yield x, y
            for cx, cy in zip(x.children, y.children):
                yield from pairs(cx, cy)

        seen = {"kept": 0, "new": 0, "new child": 0}
        for top_a, top_b in zip(a.corpses.items + [ga], b.corpses.items + [gb]):
            for x, y in pairs(top_a, top_b):
                if x.compact or x.flag(16) or x.flag(25):  # no id: bytes kept
                    self.assertEqual(y.raw, x.raw, x.code)
                    seen["kept"] += 1
                    continue
                self.assertNotEqual(
                    get_bits(y.raw, 111, 32), get_bits(x.raw, 111, 32), x.code
                )
                # nothing but the id changed
                rx, ry = bytearray(x.raw), bytearray(y.raw)
                set_bits(rx, 111, 32, 0)
                set_bits(ry, 111, 32, 0)
                self.assertEqual(ry, rx, x.code)
                seen["new child" if x.mode == MODE_SOCKET else "new"] += 1
        # corpse 1: 1 item + 2 runes; corpse 2: 2 items + 2 jewels; golem: 1 item + 2 jewels
        self.assertEqual(seen, {"kept": 2, "new": 4, "new child": 4})

    def test_copy_character_refusals_write_nothing(self):
        self.mgr.run("clone", {"name": self.name, "new_name": "Gone"})
        self.mgr.run("set_gold", {"name": "Gone", "gold": 5})  # Gone has a backup now
        (self.save / "Gone.d2s").unlink()

        def files():
            return {f.name: f.read_bytes() for f in self.save.iterdir()}

        before = files()
        for new, why in (
            (self.name.swapcase(), "already in this folder"),
            ("ab1", "2-15 letters"),
            ("Con", "Windows keeps"),
            ("Gone", "no longer in the Save folder"),
            ("  ", "Type a name"),
        ):
            body = {"name": self.name, "new_name": new}
            r = json.loads(self.req("/api/copy_character", body)[1])
            self.assertIn(why, r.get("error", ""), (new, r))
            self.assertEqual(files(), before, new)
        self.running = True
        body = {"name": self.name, "new_name": "Fresh"}
        r = json.loads(self.req("/api/copy_character", body)[1])
        self.assertTrue(r.get("game_running"), r)
        self.assertEqual(files(), before)

    def test_a_backup_that_does_not_open_is_not_put_back(self):
        f, _ = self._applied_then()
        bk = json.loads(self.req("/api/backups", {"name": self.name})[1])["backups"]
        copy = self.mgr.backup_dir / bk[0]["id"] / f"{self.name}.d2s"
        copy.write_bytes(copy.read_bytes()[:200])
        now = f.read_bytes()
        st, raw = self.req("/api/restore", {"name": self.name, "id": bk[0]["id"], "force": True})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["error"].startswith("Nothing was put back"), raw)
        self.assertEqual(f.read_bytes(), now)

    def test_one_do_it_is_one_backup_row_and_put_back_undoes_all_of_it(self):
        f = self.save / f"{self.name}.d2s"
        before = f.read_bytes()
        res = self.app.rv.resolve([{"do": "level", "level": 70}, {"do": "gold", "gold": 1234}], self.name)
        self.app.plans = {"pg": {"steps": res.steps, "time": 0}}
        self.assertEqual(len(json.loads(self.req("/api/apply", {"id": "pg"})[1])["done"]), 2)
        self.assertIsNone(self.mgr.group)   # cleared once the press is done
        raw = self.mgr.run("backups", {"name": self.name})["backups"]
        self.assertEqual(len(raw), 2)
        self.assertTrue(raw[0]["group"] and raw[0]["group"] == raw[1]["group"])
        bk = json.loads(self.req("/api/backups", {"name": self.name})[1])["backups"]
        self.assertEqual(len(bk), 1)
        self.assertEqual(bk[0]["more"], 1)
        self.assertEqual(bk[0]["id"], raw[1]["id"])   # the older one: the file from before the press
        out = json.loads(self.req("/api/restore", {"name": self.name, "id": bk[0]["id"], "force": True})[1])
        self.assertIn("and 1 more change saved with it", out["done"])
        self.assertEqual(f.read_bytes(), before)
        bk = json.loads(self.req("/api/backups", {"name": self.name})[1])["backups"]
        self.assertEqual([b["more"] for b in bk], [0, 1])   # the Put back is a press of its own

    def test_a_backup_without_a_group_is_its_own_row_and_put_back_as_before(self):
        f = self.save / f"{self.name}.d2s"
        before = f.read_bytes()
        old = self.mgr.run("set_level", {"name": self.name, "level": 60})["backup"]   # made outside a press
        self.assertNotIn("group", json.loads((self.mgr.backup_dir / old / "meta.json").read_text()))
        self._applied_then()
        bk = json.loads(self.req("/api/backups", {"name": self.name})[1])["backups"]
        self.assertEqual(len(bk), 2)
        self.assertEqual(bk[1]["id"], old)
        self.assertFalse({"more", "group"} & set(bk[1]))
        out = json.loads(self.req("/api/restore", {"name": self.name, "id": old, "force": True})[1])
        self.assertNotIn("more change", out["done"])
        self.assertEqual(f.read_bytes(), before)

    def test_a_backup_group_that_is_not_hex_is_refused(self):
        f, _ = self._applied_then()
        bid = self.mgr.run("backups", {"name": self.name})["backups"][0]["id"]
        now = f.read_bytes()
        for bad in ("../" + "a" * 8, "ABCDEF12", "abc", "a" * 33, 12):
            with self.assertRaisesRegex(Refused, "bad backup group"):
                self.mgr.run("restore", {"name": self.name, "backup": bid, "group": bad})
        self.assertEqual(f.read_bytes(), now)

    def test_a_deleted_character_is_listed_and_brought_back_only_by_a_press(self):
        f, _ = self._applied_then()
        bid = self.mgr.run("backups", {"name": self.name})["backups"][0]["id"]
        copy = (self.mgr.backup_dir / bid / f.name).read_bytes()
        f.unlink()
        gone = json.loads(self.req("/api/state")[1])["gone"]
        self.assertEqual([(g["name"], g["file"], g["count"]) for g in gone], [(self.name, f.name, 1)])
        err = json.loads(self.req("/api/character", {"name": self.name})[1])["error"]
        self.assertTrue(err.startswith(f"{self.name} is no longer in the Save folder"), err)
        self.assertFalse(f.exists())   # looking never makes it
        r = json.loads(self.req("/api/backups", {"name": self.name})[1])
        self.assertEqual((r["name"], r.get("gone"), r["played"]), (self.name, True, False))
        self.assertEqual([(b["id"], b["same"]) for b in r["backups"]], [(bid, False)])
        out = json.loads(self.req("/api/restore", {"name": self.name, "id": bid})[1])
        self.assertIn(f"{self.name} brought back as it was before", out.get("done", ""), out)
        self.assertEqual(out["files"], [f.name])
        self.assertEqual(f.read_bytes(), copy)
        self.assertEqual(json.loads(self.req("/api/state")[1])["gone"], [])
        self.assertIn("view", json.loads(self.req("/api/character", {"name": self.name})[1]))
        self.assertIn("error", json.loads(self.req("/api/undo", {})[1]))   # no earlier copy: Undo clears itself
        self.assertEqual(f.read_bytes(), copy)   # and never deletes the file

    def test_a_renamed_save_is_not_listed_as_gone(self):
        f, _ = self._applied_then()
        f.rename(self.save / "Other.d2s")   # renamed in Windows: the character inside is still self.name
        self.assertEqual([g["name"] for g in self.mgr.gone_files()], [self.name])
        self.assertEqual(json.loads(self.req("/api/state")[1])["gone"], [])

    def test_a_deleted_character_without_backups_is_not_listed(self):
        f = self.save / f"{self.name}.d2s"
        f.unlink()
        self.assertEqual(json.loads(self.req("/api/state")[1])["gone"], [])
        r = json.loads(self.req("/api/backups", {"name": self.name})[1])
        self.assertTrue(r["error"].startswith("No character named"), r)
        r = json.loads(self.req("/api/restore", {"name": self.name, "id": "x"})[1])
        self.assertEqual(r["error"], "Which character, and which copy?")
        self.assertFalse(f.exists())


class PatchFollow(LocalPage):
    """A PD2 update made while the app is open: read once the install holds still; until then nothing is written."""

    def setUp(self):
        super().setUp()
        self.fp = {"install": "aaaa", "pinned": "aaaa"}   # no real install: the two fingerprints the app compares
        self.app._install_fp = lambda: self.fp["install"]
        self.app._pinned_fp = lambda: self.fp["pinned"]

    def test_a_new_install_is_read_once_it_holds_still(self):
        import threading
        from localedit.app import PATCH_POLL
        read = threading.Event()
        self.app._load_tables = read.set
        self.assertEqual(self.app.tables_state, "ready")
        t = 1000.0
        for i, fp in enumerate(["bbbb", "cccc", "dddd"]):   # the launcher still writing: never followed
            self.fp["install"] = fp
            self.app._patch_tick(t + i * PATCH_POLL)
            self.assertFalse(read.is_set())
        self.app._patch_tick(t + 2 * PATCH_POLL + 1)        # too soon after the last check: not a check
        self.assertFalse(read.is_set())
        self.app._patch_tick(t + 3 * PATCH_POLL)            # the same new fingerprint twice in a row
        self.assertTrue(read.wait(5))
        self.assertEqual(self.app.tables_state, "loading")
        self.assertIsNone(self.app.rv)

    def test_each_read_of_the_tables_is_counted(self):
        n = self.app.state()["tables_gen"]
        self.assertGreaterEqual(n, 1)
        self.app._load_tables()
        self.assertEqual(self.app.state()["tables_gen"], n + 1)

    def test_the_selection_stays_while_the_tables_are_read(self):
        self.app.selected = self.name
        self.app.tables_state, self.app.rv = "loading", None
        st = json.loads(self.req("/api/state")[1])
        self.assertEqual(st["characters"], [])
        self.assertEqual(st["selected"], self.name)

    def test_do_it_waits_for_the_new_tables_and_keeps_the_plan(self):
        f = self.save / f"{self.name}.d2s"
        before = f.read_bytes()
        res = self.app.rv.resolve([{"do": "level", "level": 70}], self.name)
        self.app.plans = {"pf": {"steps": res.steps, "time": 0}}
        self.fp["install"] = "bbbb"
        out = json.loads(self.req("/api/apply", {"id": "pf"})[1])
        self.assertIn("Project Diablo 2 was updated", out["error"])
        self.app.tables_state = "loading"
        out = json.loads(self.req("/api/apply", {"id": "pf"})[1])
        self.assertIn("reading Project Diablo 2's tables", out["error"])
        self.assertEqual(out["done"], [])
        self.app.tables_state, self.app.problem = "error", "The game's tables could not be read: locked"
        out = json.loads(self.req("/api/apply", {"id": "pf"})[1])   # a failed read: no reload comes by itself
        self.assertEqual(out["error"], "The game's tables could not be read: locked. Press Try again. "
                                       "Nothing was written.")
        self.app.problem = ""
        self.assertIn("pf", self.app.plans)
        self.assertEqual(f.read_bytes(), before)
        self.app.tables_state, self.fp["pinned"] = "ready", "bbbb"   # the new tables read: the kept plan is written
        self.assertEqual(len(json.loads(self.req("/api/apply", {"id": "pf"})[1])["done"]), 1)
        self.assertEqual(self.char().level, 70)

    def test_undo_and_put_back_wait_for_the_new_tables(self):
        f, before = self._applied_then()
        last = self.app.last
        self.fp["install"] = "bbbb"
        self.assertTrue(self.app._patched())
        out = json.loads(self.req("/api/undo", {})[1])
        self.assertIn("Project Diablo 2 was updated", out["error"])
        self.assertIs(self.app.last, last)
        out = json.loads(self.req("/api/restore", {"name": self.name, "id": "x", "force": True})[1])
        self.assertIn("Project Diablo 2 was updated", out["error"])
        self.assertNotEqual(f.read_bytes(), before)
        self.fp["pinned"] = "bbbb"
        self.assertEqual(json.loads(self.req("/api/undo", {})[1])["files"], [self.name])
        self.assertEqual(f.read_bytes(), before)


class CharacterTab(LocalPage):
    """The Character tab (issue #8): what it draws, and its changes: tried on a copy, shown, then written."""

    who = "PaladinHammerdi"

    def post(self, path, body):
        st, raw = self.req(path, body)
        self.assertEqual(st, 200, raw)
        return json.loads(raw)

    def change(self, *steps):
        return self.post("/api/change", {"name": self.who, "steps": list(steps)})

    def setUp(self):
        super().setUp()
        self.view = self.post("/api/character", {"name": self.who})["view"]
        self.file = self.save / f"{self.who}.d2s"
        self.before = self.file.read_bytes()

    def stored(self, view, place):
        return [i for i in view["items"] if i["mode"] == 0 and i["where"].startswith(place + " (")]

    def test_the_view_holds_what_the_tab_draws(self):
        v = self.view
        self.assertEqual(v["name"], self.who)
        self.assertEqual(sorted(v["grids"]), ["cube", "inventory", "stash"])
        self.assertIn("head", v["equip_layout"]["slots"])
        self.assertTrue(any(i["mode"] == 1 for i in v["items"]))
        self.assertTrue(all(i["key"] and i["w"] and i["h"] for i in v["items"]))
        self.assertEqual(v["stash"]["owner"], "shared")
        self.assertTrue(v["stash"]["grid"] and v["stash"]["tabs"])
        self.assertTrue(v["tabs"] and v["skills"])
        self.assertEqual(self.req("/api/character", {"name": self.who}, token=False)[0], 403)
        self.assertIn("error", self.post("/api/character", {"name": "nobody"}))

    def test_the_page_serves_its_script_and_styles(self):
        st, body = self.req("/static/character.js", token=False)
        self.assertEqual(st, 200)
        self.assertIn(b"const CV", body)
        self.assertEqual(self.req("/static/character.css", token=False)[0], 200)
        self.assertEqual(self.req("/static/index.html", token=False)[0], 404)
        self.assertEqual(self.req("/static/../app.py", token=False)[0], 404)
        self.assertIn(b"/static/character.js", self.req("/", token=False)[1])
        self.assertEqual(self.post("/api/images", {"names": ["invamu1"]})["images"], {})   # no install here

    def test_a_move_is_tried_on_a_copy_then_written_and_undone(self):
        it = self.stored(self.view, "inventory")[0]
        out = self.change({"op": "item_move", "args": {"owner": self.who, "key": it["key"], "where": "stash"}})
        self.assertEqual(self.file.read_bytes(), self.before)          # nothing is written by looking
        self.assertEqual(len(out["lines"]), 1)
        self.assertIn("-> stash", out["lines"][0])
        self.assertEqual(len(self.stored(out["view"], "stash")), len(self.stored(self.view, "stash")) + 1)
        self.assertEqual([m["name"] for d in out["details"] for m in d["moved"]], [it["name"]])
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)
        self.char(self.who)                                            # the written file parses back to itself
        now = self.post("/api/character", {"name": self.who})["view"]
        self.assertEqual(len(self.stored(now, "stash")), len(self.stored(self.view, "stash")) + 1)
        self.post("/api/undo", {})
        self.assertEqual(self.file.read_bytes(), self.before)

    def _moved_to_the_stash(self):
        it = self.stored(self.view, "inventory")[0]
        out = self.change({"op": "item_move", "args": {"owner": self.who, "key": it["key"], "where": "shared:2",
                                                       "to_owner": "shared", "x": 0, "y": 0}})
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)

    def test_undo_of_a_move_to_the_stash_puts_back_both_files_or_neither(self):
        stash = self.save / STASH.name
        stash_before = stash.read_bytes()
        self._moved_to_the_stash()
        moved = (self.file.read_bytes(), stash.read_bytes())
        self.assertNotEqual(moved, (self.before, stash_before))
        real = self.mgr._put_file
        for bad in (STASH.name, self.file.name):   # whichever file goes first, the other failing puts it back
            def put(p, data, bad=bad):
                if p.name == bad:
                    raise OSError(errno.ENOSPC, "full")
                return real(p, data)
            with mock.patch.object(self.mgr, "_put_file", side_effect=put):
                r = self.post("/api/undo", {})
            self.assertTrue(r["error"].startswith("Nothing was put back"), r)
            self.assertEqual((self.file.read_bytes(), stash.read_bytes()), moved)   # never one file without the other
            self.assertIs(json.loads(self.req("/api/state")[1])["can_undo"], True)
        dirs = set(self.mgr.backup_dir.iterdir())
        r = self.post("/api/undo", {})   # no "changed since" warning: the rolled-back write was not play
        self.assertCountEqual(r["files"], [self.who, "shared"])
        self.assertEqual((self.file.read_bytes(), stash.read_bytes()), (self.before, stash_before))
        self.assertEqual(len(set(self.mgr.backup_dir.iterdir()) - dirs), 1)   # one write: one Backups row
        self.assertIs(json.loads(self.req("/api/state")[1])["can_undo"], False)

    def test_undo_leaves_a_stash_the_change_made_and_puts_back_the_rest(self):
        stash = self.save / STASH.name
        now = stash.read_bytes()
        self.post("/api/apply", {"id": self.change({"op": "set_gold", "args": {"name": self.who, "gold": 7}})["id"]})
        last = self.app.last
        last["by_file"][STASH.name] = last["by_file"][f"{self.who}.d2s"]   # that backup holds no stash
        r = self.post("/api/undo", {})
        self.assertEqual(r["files"], [self.who], r)
        self.assertIn("Left as it is: the shared stash (this change made it", r["note"])
        self.assertEqual((self.file.read_bytes(), stash.read_bytes()), (self.before, now))
        self.assertIsNone(self.app.last)

    def test_a_hardcore_stash_change_is_named_in_the_undo_warning(self):
        self.app.last = {"restore": [], "by_file": {}, "lines": ["x"], "created": [],
                         "stamp": {STASH.name: (0, 0), HC_STASH_FILE: (0, 0)}, "files": [STASH.name, HC_STASH_FILE]}
        warn = self.post("/api/undo", {})["warn"]
        self.assertTrue(warn.startswith("the hardcore shared stash, the shared stash changed since"), warn)

    def test_a_deleted_character_comes_back_alone_after_a_move_with_the_stash(self):
        stash = self.save / STASH.name
        self._moved_to_the_stash()
        now = stash.read_bytes()
        self.file.unlink()
        r = self.post("/api/backups", {"name": self.who})
        self.assertTrue(r["gone"])
        bid = r["backups"][0]["id"]
        self.assertEqual(r["backups"][0]["also"], ["the shared stash"])
        warn = self.post("/api/restore", {"name": self.who, "id": bid})["warn"]
        self.assertTrue(warn.startswith(f"{self.who} alone is brought back"), warn)
        self.assertIn("also wrote the shared stash", warn)
        self.assertFalse(self.file.exists())
        out = self.post("/api/restore", {"name": self.who, "id": bid, "force": True})
        self.assertEqual(out["files"], [self.file.name], out)
        self.assertEqual(self.file.read_bytes(), self.before)
        self.assertEqual(stash.read_bytes(), now)   # the item moved is in both now, as the warning said

    def test_a_deleted_shared_stash_comes_back_alone(self):
        stash, hc = self.save / STASH.name, self.save / HC_STASH_FILE
        before = stash.read_bytes()
        self._moved_to_the_stash()
        now, char_now = stash.read_bytes(), self.file.read_bytes()
        hc.write_bytes(before)   # the hardcore one is here: never put back with it
        bid = self.mgr.run("backups", {"name": STASH.stem})["backups"][0]["id"]
        (self.mgr.backup_dir / bid / HC_STASH_FILE).write_bytes(now)   # an older copy a bare "shared" would write
        stash.unlink()
        v = self.post("/api/character", {"name": self.who})["view"]["stash"]
        self.assertEqual((v["present"], v["backed_up"]), (False, True))
        self.assertIn("BISburg kept copies of it", v["note"])
        r = self.post("/api/backups", {"name": self.who, "stash": True})
        self.assertEqual(([b["id"] for b in r["backups"]], r.get("gone")), ([bid], True))
        self.assertIn(self.who, self.post("/api/restore", {"name": self.who, "id": bid, "stash": True})["warn"])
        out = self.post("/api/restore", {"name": self.who, "id": bid, "stash": True, "force": True})
        self.assertEqual(out["files"], [STASH.name], out)
        self.assertEqual((stash.read_bytes(), hc.read_bytes(), self.file.read_bytes()), (before, before, char_now))

    def test_a_later_step_works_on_what_an_earlier_one_made(self):
        it = self.stored(self.view, "inventory")[0]
        out_to = {"op": "item_move", "args": {"owner": self.who, "key": it["key"], "where": "shared:2",
                                              "to_owner": "shared", "x": 0, "y": 0}}
        out = self.change(out_to)
        there = [i for i in out["view"]["stash"]["items"] if i["location"] == 2]
        self.assertEqual([(i["name"], i["x"], i["y"]) for i in there], [(it["name"], 0, 0)])
        back = {"op": "item_move", "args": {"owner": "shared", "key": there[0]["key"], "where": "inventory",
                                            "to_owner": self.who, "x": it["x"], "y": it["y"]}}
        out = self.change(out_to, back)
        self.assertEqual(len(out["lines"]), 2)
        self.assertEqual(out["view"]["stash"]["items"], [])
        for d in out["details"]:                                       # there and back: nothing to show
            self.assertEqual((d["rows"], d["added"], d["removed"], d["moved"]), ([], [], [], []))

    def test_a_refused_step_names_itself(self):
        gold = {"op": "set_gold", "args": {"name": self.who, "gold": 5}}
        gone = {"op": "item_remove", "args": {"owner": self.who, "key": "000000000000"}}
        out = self.change(gold, gone)
        self.assertEqual(out["failed"], 1)
        self.assertIn("not there", out["error"])
        self.assertNotIn("view", out)
        for bad in ([{"op": "forge_item", "args": {}}],
                    [{"op": "item_remove", "args": {"owner": self.who, "key": "k", "copy": True}}],
                    [{"op": "set_level", "args": {"name": self.who, "level": "9"}}],
                    [{"op": "set_level", "args": {"name": self.who, "level": True}}],
                    [{"op": "set_stats", "args": {"name": self.who}}],
                    [{"op": "set_skills", "args": {"name": self.who, "skills": {"Blessed Hammer": 20}}}],
                    "x", [gold] * 41):
            out = self.post("/api/change", {"name": self.who, "steps": bad})
            self.assertIn("error", out, bad)
            self.assertNotIn("failed", out, bad)                       # refused before any copy is made
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_numbers_and_skills(self):
        sk = self.view["skills"][0]
        out = self.change({"op": "set_level", "args": {"name": self.who, "level": 80, "grant_points": True}},
                          {"op": "set_stats", "args": {"name": self.who, "strength": 200}},
                          {"op": "set_skills", "args": {"name": self.who, "skills": {str(sk["id"]): 20}}},
                          {"op": "set_gold", "args": {"name": self.who, "gold": 4321}})
        v = out["view"]
        self.assertEqual((v["summary"]["level"], v["stats"]["strength"], v["summary"]["gold"]), (80, 200, 4321))
        self.assertEqual(next(s for s in v["skills"] if s["id"] == sk["id"])["points"], 20)
        self.assertIn("level 75 -> 80", out["lines"][0])
        self.assertIn(f"{sk['name']} {sk['points']} -> 20", out["lines"][2])
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 4)
        self.assertEqual(self.char(self.who).level, 80)

    def test_take_off_and_put_on(self):
        worn = next(i for i in self.view["items"] if i["where"] == "equipped head")
        off = {"op": "item_move", "args": {"owner": self.who, "key": worn["key"], "where": "stash"}}
        out = self.change(off)
        self.assertFalse([i for i in out["view"]["items"] if i["where"] == "equipped head"])
        held = next(i for i in self.stored(out["view"], "stash") if i["name"] == worn["name"])
        out = self.change(off, {"op": "equip_item", "args": {"name": self.who, "owner": self.who,
                                                             "key": held["key"], "slot": "head"}})
        self.assertEqual([i["name"] for i in out["view"]["items"] if i["where"] == "equipped head"], [worn["name"]])
        self.assertIn("put on", out["lines"][1])

    def test_mercenary_gear_goes_off_and_back(self):
        merc = self.view["mercenary"]
        if not merc.get("present") or merc.get("dead") or not merc.get("items"):
            self.skipTest("the test character's mercenary wears nothing")
        it = merc["items"][0]
        off = {"op": "merc_unequip", "args": {"name": self.who, "slot": it["where"].replace("equipped ", ""),
                                              "where": "stash"}}
        out = self.change(off)
        self.assertNotIn(it["name"], [i["name"] for i in out["view"]["mercenary"]["items"]])
        held = next(i for i in self.stored(out["view"], "stash") if i["name"] == it["name"])
        out = self.change(off, {"op": "merc_equip", "args": {"name": self.who, "owner": self.who, "key": held["key"]}})
        self.assertIn(it["name"], [i["name"] for i in out["view"]["mercenary"]["items"]])
        self.assertIn("mercenary: put on", out["lines"][1])

    def labels(self, q):
        return [i["label"] for i in self.app.find_items(q)["items"]]

    def test_add_item_search_matches_names_not_the_labels_wrapper_words(self):
        self.assertFalse([x for x in self.labels("ik armor") if "Spiked Shield" in x])
        self.assertEqual(self.app.find_items("item")["items"], [])
        self.assertEqual(self.app.find_items("misc")["items"], [])
        self.assertEqual(self.app.find_items("set item")["items"], [])
        self.assertTrue(self.labels("infinty")[0].startswith("Infinity"))   # a misspelled name is still found

    def test_add_item_search_tells_same_name_rows_apart(self):
        got = self.labels("cold die facet")
        self.assertEqual(len(got), 1, got)
        self.assertIn("Blizzard", got[0])

    def test_add_item_search_puts_a_short_names_unique_first(self):
        got = self.labels("shako")
        crest = next(i for i, x in enumerate(got) if x.startswith("Harlequin Crest"))
        plain = next(i for i, x in enumerate(got) if x.startswith("Shako"))
        self.assertLess(crest, plain)

    def test_add_item_search_offers_the_horadric_cube(self):
        hit = next(i for i in self.app.find_items("horadric cube")["items"] if i["label"].startswith("Horadric Cube"))
        out = self.app.make(self.who, hit["n"], "inventory", [])
        self.assertEqual([(s["op"], s["args"]["code"]) for s in out["steps"]], [("item_add", "box")])

    def test_add_item_make_works_when_the_sheet_fails(self):
        from unittest import mock
        n = self.app.find_items("enigma")["items"][0]["n"]
        real = self.app.mgr.run
        asked = []

        def run(op, args=None, *a, **kw):
            if op == "sheet":
                asked.append(op)
                raise KeyError("sheet")
            return real(op, args, *a, **kw)

        with mock.patch.object(self.app.mgr, "run", run):
            out = self.app.make(self.who, n, "inventory", [])
        self.assertTrue(asked)
        self.assertIn("steps", out, out)

    def test_add_item_search_runeword_with_base(self):
        for q in ("spirit monarch", "monarch spirit", "spirit in a monarch"):
            rows = self.app.find_items(q)["items"]
            self.assertTrue(rows, q)
            self.assertEqual((rows[0]["kind"], rows[0]["label"], rows[0].get("base")),
                             ("runeword", "Spirit (Monarch)", "uit"), q)
        for q, want_label, want_base in (
            ("cta crystal sword", "Call to Arms (Crystal Sword)", "crs"),
            ("infinity thresher", "Infinity (Thresher)", "7s8"),
            ("enigma mage plate", "Enigma (Mage Plate)", "xtp"),
        ):
            rows = self.app.find_items(q)["items"]
            self.assertTrue(rows, q)
            self.assertEqual((rows[0]["kind"], rows[0]["label"], rows[0].get("base")),
                             ("runeword", want_label, want_base), q)
        for q in ("spirit buckler", "enigma monarch"):
            rows = self.app.find_items(q)["items"]
            self.assertFalse([r for r in rows if "base" in r], (q, rows))
        spirit_only = self.app.find_items("spirit")["items"]
        self.assertEqual(spirit_only[0]["label"], "Spirit (runeword)")
        self.assertFalse([r for r in spirit_only if "base" in r])
        # an item's whole name stays first: the unique Spirit Ward, then Spirit made in a Ward
        rows = self.app.find_items("spirit ward")["items"]
        self.assertEqual(rows[0]["kind"], "unique", rows)
        self.assertNotIn("base", rows[0])
        self.assertTrue(rows[0]["label"].startswith("Spirit Ward"), rows)
        self.assertIn({"n": spirit_only[0]["n"], "kind": "runeword", "label": "Spirit (Ward)", "base": "uts"}, rows)
        # a word that names many bases ("armor", "sword") makes no base rows: the first row is as before,
        # the runeword in the best base the character can use
        enigma_n = self.app.find_items("enigma")["items"][0]["n"]
        for q, want in (("enigma armor", (enigma_n, "Enigma (runeword)")),
                        ("spirit sword", (spirit_only[0]["n"], "Spirit (runeword)"))):
            rows = self.app.find_items(q)["items"]
            self.assertFalse([r for r in rows if "base" in r], (q, rows))
            self.assertEqual((rows[0]["n"], rows[0]["label"]), want, q)
        made = self.app.make(self.who, enigma_n, "stash", [], base=None)   # the base it can hold, as before
        self.assertEqual((made["steps"][0]["args"]["spec"]["base"], made["label"]), ("brs", "Enigma (Breast Plate)"))

    def test_add_item_make_runeword_with_base(self):
        hit = self.app.find_items("spirit monarch")["items"][0]
        out = self.post("/api/make", {"name": self.who, "n": hit["n"], "where": "stash", "steps": [], "base": "uit"})
        self.assertEqual(len(out["steps"]), 1, out)
        step = out["steps"][0]
        self.assertEqual(step["op"], "forge_item")
        self.assertEqual(step["args"]["spec"]["base"], "uit")
        tried = self.app.change(self.who, out["steps"])
        self.assertIn("view", tried, tried)
        in_stash = [i for i in self.stored(tried["view"], "stash")
                    if "Spirit" in i["name"] and i["code"].strip() == "uit"]
        self.assertEqual(len(in_stash), 1, self.stored(tried["view"], "stash"))

        enigma_n = self.app.find_items("enigma")["items"][0]["n"]
        bad_row = self.app.make(self.who, enigma_n, "stash", [], base="uit")
        self.assertIn("cannot be made", bad_row.get("error", ""), bad_row)

        shako_n = self.app.find_items("shako")["items"][0]["n"]
        for n, base in ((hit["n"], "zzz"), (hit["n"], ""), (hit["n"], "r30"), (hit["n"], 123), (shako_n, "uit")):
            err = self.app.make(self.who, n, "stash", [], base=base)
            self.assertEqual(err, {"error": "which item, and where?"}, (n, base, err))

    def test_add_item_make_class_only_runeword_on_sorceress(self):
        chaos_n = self.app.find_items("chaos")["items"][0]["n"]
        out = self.app.make("Phasinghydravid", chaos_n, "stash", [])
        self.assertIn("steps", out, out)
        self.assertEqual(len(out["steps"]), 1)
        self.assertEqual(out["steps"][0]["op"], "forge_item")
        tried = self.app.change("Phasinghydravid", out["steps"])
        self.assertIn("view", tried, tried)

    def test_preview_shows_sockets_defense_ethereal_and_quantity_edits(self):
        shako_id = next(
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("index") == "Harlequin Crest"
        )
        self.mgr.run(
            "forge_item",
            {
                "owner": self.who,
                "where": "inventory",
                "spec": {"quality": "unique", "id": shako_id},
            },
        )
        items = self.mgr.run("items", {"owner": self.who})["items"]
        shako = next(i for i in items if "Harlequin Crest" in i["name"])
        opts = charview.item_options(self.mgr, self.who, shako["key"])
        def_roll = next(r for r in opts["rolls"] if r["key"] == "def")
        new_def = (
            def_roll["min"] if def_roll["value"] != def_roll["min"] else def_roll["max"]
        )

        cases = [
            (
                {"sockets": 2},
                lambda ch: (ch["old"]["sockets"], ch["new"]["sockets"]) == (0, 2),
            ),
            (
                {"rolls": {"def": new_def}},
                lambda ch: (
                    ch["old"]["defense"] != ch["new"]["defense"]
                    and ch["new"]["defense"] == new_def
                ),
            ),
            (
                {"ethereal": True},
                lambda ch: (
                    (ch["old"]["ethereal"], ch["new"]["ethereal"]) == (False, True)
                ),
            ),
        ]
        for changes, check_ch in cases:
            out = self.change(
                {
                    "op": "item_edit",
                    "args": {
                        "owner": self.who,
                        "key": shako["key"],
                        "changes": changes,
                    },
                }
            )
            mine = next(d for d in out["details"] if d["who"] == self.who)
            self.assertEqual(
                (len(mine["changed"]), mine["added"], mine["removed"]),
                (1, [], []),
                changes,
            )
            self.assertTrue(check_ch(mine["changed"][0]), (changes, mine["changed"][0]))

        stack = next(i for i in items if (i.get("quantity") or 0) > 10)
        out = self.change(
            {
                "op": "item_edit",
                "args": {
                    "owner": self.who,
                    "key": stack["key"],
                    "changes": {"quantity": 7},
                },
            }
        )
        mine = next(d for d in out["details"] if d["who"] == self.who)
        self.assertEqual(
            (len(mine["changed"]), mine["added"], mine["removed"]), (1, [], [])
        )
        ch = mine["changed"][0]
        self.assertEqual(
            (ch["old"]["quantity"], ch["new"]["quantity"]), (stack["quantity"], 7)
        )

    def test_preview_pairs_in_place_base_upgrade_as_changed(self):
        viper_id = next(
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("index") == "Skin of the Vipermagi"
        )
        trang_id = next(
            i
            for i, r in enumerate(TABLES.sets)
            if r.get("index") == "Trang-Oul's Claws"
        )
        for spec, label in (
            ({"quality": "unique", "id": viper_id}, "Skin of the Vipermagi"),
            ({"quality": "set", "id": trang_id}, "Trang-Oul's Claws"),
        ):
            self.mgr.run(
                "forge_item", {"owner": self.who, "where": "inventory", "spec": spec}
            )
            it = next(
                i
                for i in self.mgr.run("items", {"owner": self.who})["items"]
                if label in i["name"]
            )
            opts = charview.item_options(self.mgr, self.who, it["key"])
            target = opts["upgrades"][0]["base"]
            out = self.change(
                {
                    "op": "item_edit",
                    "args": {
                        "owner": self.who,
                        "key": it["key"],
                        "changes": {"upgrade": target},
                    },
                }
            )
            mine = next(d for d in out["details"] if d["who"] == self.who)
            self.assertEqual(
                (len(mine["changed"]), mine["added"], mine["removed"]),
                (1, [], []),
                label,
            )
            ch = mine["changed"][0]
            self.assertNotEqual(ch["old"]["base"], ch["new"]["base"], label)
            self.assertEqual(ch["name"], ch["new"]["name"], label)

    def test_item_options_includes_upgrade_quantity_for_stackable_unique(self):
        titans_id = next(
            i
            for i, r in enumerate(TABLES.uniques)
            if r.get("index") == "Titan's Revenge"
        )
        self.mgr.run(
            "forge_item",
            {
                "owner": self.who,
                "where": "inventory",
                "spec": {"quality": "unique", "id": titans_id},
            },
        )
        titans = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if "Titan's Revenge" in i["name"]
        )
        opts = charview.item_options(self.mgr, self.who, titans["key"])
        self.assertGreater((opts.get("quantity") or {}).get("max", 0), 1)
        self.assertTrue(opts["upgrades"])
        for u in opts["upgrades"]:
            self.assertIsInstance(u.get("quantity"), dict, u)
            self.assertGreater(u["quantity"]["max"], 1, u)

    def _played(self, key, fix=None, unid_rolls=False):
        """The item as play leaves it (worn, broken, charges spent, unidentified), written into the file:
        `fix` changes its decoded fields; unid_rolls makes it a format-105 unidentified unique with the
        game's roll values (D444.1). Its new key."""
        c = Character.parse(self.file.read_bytes(), TABLES)
        n = next(n for n, x in enumerate(c.items.items) if item_key(x) == key)
        it = c.items.items[n]
        if unid_rolls:
            dec = itemedit.decode(it, TABLES)
            at = dec.name_at[1] + 1 + (96 if get_bits(bytes(it.raw), dec.name_at[1], 1) else 0)
            v = int.from_bytes(it.raw, "little")
            v = v & ((1 << at) - 1) | (1 | 0x2468ACE << 4) << at | v >> at << at + 36   # 1 value, 32 bits
            raw = bytearray(v.to_bytes(len(it.raw) + 5, "little"))
            set_bits(raw, 48, 10, 105)
            set_bits(raw, 16 + FLAG_IDENTIFIED, 1, 0)
            new = parse_item(bytes(raw), 0, TABLES)[0]
        else:
            pl = itemedit.plan(TABLES, it, None, view=False)
            fix(pl.dec)
            new = itemedit.build(TABLES, it, pl)
        c.items.items[n] = new
        self.file.write_bytes(c.to_bytes())
        self.char(self.who)
        return item_key(new)

    def _edit(self, key, changes):
        return {"op": "item_edit", "args": {"owner": self.who, "key": key, "changes": changes}}

    def _mine(self, out):
        mine = next(d for d in out["details"] if d["who"] == self.who)
        self.assertEqual((len(mine["changed"]), mine["added"], mine["removed"]), (1, [], []))
        return mine["changed"][0]

    def test_a_rare_or_crafted_item_is_renamed_in_place(self):
        it = next(i for i in self.view["items"] if i["where"] == "equipped gloves")
        self.assertEqual(it["quality"], "crafted")
        rn = charview.item_options(self.mgr, self.who, it["key"])["rare_name"]
        pre, suf = dict(map(tuple, rn["prefixes"])), dict(map(tuple, rn["suffixes"]))
        self.assertTrue(pre and suf and len(rn["current"]) == 2)
        p = next(x for x in pre if x != rn["current"][0])
        x = next(x for x in suf if x != rn["current"][1])
        bad = next(b for b in range(256) if b not in pre)
        for wrong in ([bad, x], [p], [p, 256], [p, True], "Doom Gyre"):
            r = self.post("/api/change", {"name": self.who, "steps": [self._edit(it["key"], {"rare_name": wrong})]})
            self.assertIn("error", r, wrong)
        out = self.change(self._edit(it["key"], {"rare_name": [p, x]}))
        self.assertIn(f'named "{pre[p]} {suf[x]}"', out["lines"][0])
        ch = self._mine(out)
        self.assertEqual((ch["old"]["name"], ch["new"]["name"].split(" (")[0]), (it["name"], f"{pre[p]} {suf[x]}"))
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)
        now = self.post("/api/character", {"name": self.who})["view"]
        self.assertEqual([i["name"] for i in now["items"] if i["where"] == "equipped gloves"], [ch["new"]["name"]])

    def test_repair_and_recharge_are_offered_only_when_needed(self):
        boots = next(i for i in self.view["items"] if i["where"] == "equipped feet")
        o = charview.item_options(self.mgr, self.who, boots["key"])
        self.assertEqual((o["repair"], o["recharge"], "durability" in o), (False, False, False))
        key = self._played(boots["key"], lambda d: setattr(d, "dur", 3))
        o = charview.item_options(self.mgr, self.who, key)
        full = o["durability"]["max"]
        self.assertEqual((o["repair"], o["durability"]), (True, {"current": 3, "max": full}))

        def broke(d):
            d.dur, d.flags = 0, d.flags | 1 << itemedit.FLAG_BROKEN
        key = self._played(key, broke)
        o = charview.item_options(self.mgr, self.who, key)
        self.assertEqual((o["repair"], o["durability"]), (True, {"current": 0, "max": full, "broken": True}))
        out = self.change(self._edit(key, {"repair": True}))
        self.assertIn("repaired", out["lines"][0])
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)
        now = next(i for i in self.mgr.run("items", {"owner": self.who})["items"] if i["where"] == "equipped feet")
        o = self.mgr.run("item_edit_preview", {"owner": self.who, "key": now["key"]})["options"]
        self.assertEqual((o["durability"], o["needs_repair"]), ({"current": full, "max": full}, False))

        uid = next(i for i, r in enumerate(TABLES.uniques) if r.get("index") == "Nature's Peace")
        self.mgr.run("forge_item", {"owner": self.who, "where": "inventory", "spec": {"quality": "unique", "id": uid}})
        ring = next(i for i in self.mgr.run("items", {"owner": self.who})["items"] if "Nature's Peace" in i["name"])
        o = charview.item_options(self.mgr, self.who, ring["key"])
        self.assertEqual((o["recharge"], o["repair"]), (False, False))

        def spent(d):
            for m in itemedit._charged(TABLES, d):
                m[2] &= ~0xFF
        key = self._played(ring["key"], spent)
        self.assertIs(charview.item_options(self.mgr, self.who, key)["recharge"], True)
        out = self.change(self._edit(key, {"recharge": True}))
        self.assertIn("recharged", out["lines"][0])
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)
        now = next(i for i in self.mgr.run("items", {"owner": self.who})["items"] if "Nature's Peace" in i["name"])
        self.assertEqual(now["key"], ring["key"])   # the charges are back to the same bytes as when it was made

    def test_identify_lets_an_unidentified_item_be_worn(self):
        gloves = next(i for i in self.view["items"] if i["where"] == "equipped gloves")
        off = {"op": "item_move", "args": {"owner": self.who, "key": gloves["key"], "where": "stash"}}
        self.assertEqual(len(self.post("/api/apply", {"id": self.change(off)["id"]})["done"]), 1)
        held = next(i for i in self.stored(self.post("/api/character", {"name": self.who})["view"], "stash")
                    if i["name"] == gloves["name"])
        key = self._played(held["key"], lambda d: setattr(d, "flags", d.flags & ~(1 << FLAG_IDENTIFIED)))
        o = charview.item_options(self.mgr, self.who, key)
        self.assertEqual((o["identify"], o["repair"], "identify_why" in o), (True, False, False))
        wear = {"op": "equip_item", "args": {"name": self.who, "owner": self.who, "key": key, "slot": "gloves"}}
        self.assertIn("not identified", self.post("/api/change", {"name": self.who, "steps": [wear]})["error"])
        out = self.change(self._edit(key, {"identify": True}))
        self.assertIn("identified", out["lines"][0])
        ch = self._mine(out)
        self.assertEqual((ch["old"]["unidentified"], ch["new"]["unidentified"]), (True, False))
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)
        now = next(i for i in self.stored(self.post("/api/character", {"name": self.who})["view"], "stash")
                   if i["name"] == gloves["name"])
        wear["args"]["key"] = now["key"]
        out = self.change(wear)
        self.assertEqual([i["name"] for i in out["view"]["items"] if i["where"] == "equipped gloves"], [gloves["name"]])

        uid = next(i for i, r in enumerate(TABLES.uniques) if r.get("index") == "Harlequin Crest")
        self.mgr.run("forge_item", {"owner": self.who, "where": "inventory", "spec": {"quality": "unique", "id": uid}})
        shako = next(i for i in self.mgr.run("items", {"owner": self.who})["items"] if "Harlequin Crest" in i["name"])
        key = self._played(shako["key"], unid_rolls=True)
        o = charview.item_options(self.mgr, self.who, key)
        self.assertIs(o["identify"], False)
        self.assertIn("identify this item in the game", o["identify_why"])

    def test_in_place_runeword_formation_preserves_base_and_replays_rolls(self):
        from pd2save import forge as fg

        # 1. Superior + automagic + ethereal Sacred Targe -> Spirit in place
        pab_am = next(
            i
            for i, r in enumerate(TABLES.automagic, 1)
            if r.get("spawnable", "").strip() == "1"
            and fg._types_ok(TABLES, "pab", r, "itype", "etype", 7, 5)
            and any(r.get(f"mod{k}code", "").strip() == "res-all" for k in range(1, 4))
        )
        sup_row = next(
            i
            for i, r in enumerate(TABLES.quality_items)
            if fg.superior_ok(TABLES, i, "pab") is None
            and any(r.get(f"mod{k}code", "").strip() == "ac%" for k in range(1, 3))
        )
        self.mgr.run(
            "forge_item",
            {
                "owner": self.who,
                "where": "stash",
                "spec": {
                    "quality": "superior",
                    "id": sup_row,
                    "base": "pab",
                    "automagic": pab_am,
                    "ethereal": True,
                    "sockets": 0,
                },
            },
        )
        st = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "pab"
        )
        # untouched round-trip check via itemedit.plan(..., None)
        ch_obj = Character.parse(self.file.read_bytes(), TABLES)
        raw_it = next(x for x in ch_obj.items.items if x.code.strip() == "pab")
        self.assertEqual(
            itemedit.build(
                TABLES, raw_it, itemedit.plan(TABLES, raw_it, None)
            ).to_bytes(),
            raw_it.to_bytes(),
        )

        opts = charview.item_options(self.mgr, self.who, st["key"])
        self.assertIs(opts["clear_runeword"], False)
        self.assertIn("Spirit", [w["name"] for w in opts["runewords"]])

        spirit_runes = ["r07", "r10", "r09", "r11"]
        pv = self.mgr.run(
            "item_edit_preview",
            {
                "owner": self.who,
                "key": st["key"],
                "changes": {"sockets": 4, "fillers": spirit_runes},
            },
        )
        self.assertTrue(pv["after"].get("runeword"))
        self.assertIn("Spirit", pv["after"]["name"])
        self.assertEqual(pv["after"]["quality"], "superior")
        self.assertTrue(pv["after"].get("ethereal"))
        self.assertEqual(pv["after"].get("automagic"), st.get("automagic"))
        # base defense must NOT be bumped by runeword formation
        self.assertEqual(pv["after"]["defense"], st["defense"])
        self.assertTrue(any(k.startswith("r") for k in pv["changes"].get("rolls", {})))

        # Replaying pl.changes (including r* rolls from preview) must succeed without "no roll r*"
        pv_replay = self.mgr.run(
            "item_edit_preview",
            {"owner": self.who, "key": st["key"], "changes": pv["changes"]},
        )
        self.assertEqual(pv_replay["changes"], pv["changes"])
        self.assertTrue(pv_replay["after"].get("runeword"))

        # Custom r* roll override + out-of-range refusal
        r_roll = next(
            r for r in pv["rolls"] if r["key"].startswith("r") and r["min"] < r["max"]
        )
        pv_custom = self.mgr.run(
            "item_edit_preview",
            {
                "owner": self.who,
                "key": st["key"],
                "changes": {
                    "sockets": 4,
                    "fillers": spirit_runes,
                    "rolls": {r_roll["key"]: r_roll["min"]},
                },
            },
        )
        self.assertEqual(pv_custom["changes"]["rolls"][r_roll["key"]], r_roll["min"])
        with self.assertRaises(itemedit.EditError):
            itemedit.plan(
                TABLES,
                raw_it,
                {
                    "sockets": 4,
                    "fillers": spirit_runes,
                    "rolls": {r_roll["key"]: r_roll["max"] + 50},
                },
            )

        # Preview pairs plain base -> runeword into one Changed card, and plan line says "made into Spirit"
        out = self.change(
            self._edit(st["key"], {"sockets": 4, "fillers": spirit_runes})
        )
        self.assertIn("made into Spirit", out["lines"][0])
        ch = self._mine(out)
        self.assertEqual((ch["old"]["runeword"], ch["new"]["runeword"]), (False, True))
        self.assertIn("Spirit", ch["name"])

        # 2. Staffmod preservation: Bone Wand with a single-skill stat -> White (Dol + Io)
        self.mgr.run("item_add", {"owner": self.who, "where": "stash", "code": "bwn"})
        wand = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "bwn"
        )
        ss_id = TABLES.stat("item_singleskill").id

        def add_staffmod(d):
            have = itemedit.stat_dict(d.main)
            have[(ss_id, 67)] = 3  # +3 Teeth
            d.main = itemedit.set_stats(TABLES, d.main, have, d.cols)

        wkey = self._played(wand["key"], add_staffmod)
        wpv = self.mgr.run(
            "item_edit_preview",
            {
                "owner": self.who,
                "key": wkey,
                "changes": {"sockets": 2, "fillers": ["r14", "r16"]},
            },
        )
        self.assertTrue(wpv["after"].get("runeword"))
        self.assertIn("White", wpv["after"]["name"])
        self.mgr.run(
            "item_edit", {"owner": self.who, "key": wkey, "changes": wpv["changes"]}
        )
        ch_after = Character.parse(self.file.read_bytes(), TABLES)
        white_it = next(x for x in ch_after.items.items if x.code.strip() == "bwn")
        self.assertEqual(
            itemedit.stat_dict(itemedit.decode(white_it, TABLES).main).get((ss_id, 67)),
            3,
        )

        # 3. Inferior base (quality 1) also offers runewords and forms in place
        sup_mon = next(
            i
            for i in range(len(TABLES.quality_items))
            if fg.superior_ok(TABLES, i, "uit") is None
        )
        self.mgr.run(
            "forge_item",
            {
                "owner": self.who,
                "where": "stash",
                "spec": {
                    "quality": "superior",
                    "id": sup_mon,
                    "base": "uit",
                    "sockets": 4,
                },
            },
        )
        ch_m = Character.parse(self.file.read_bytes(), TABLES)
        mon_it = next(x for x in ch_m.items.items if x.code.strip() == "uit")
        dec_m = itemedit.decode(mon_it, TABLES)
        dec_m.main = []
        raw_m = bytearray(itemedit.encode(dec_m, TABLES))
        set_bits(
            raw_m, 150, 4, 1
        )  # quality 3 (superior) -> 1 (inferior), keeping 3-bit quality_row
        inf_it = parse_item(bytes(raw_m), 0, TABLES)[0]
        ch_m.items.items[ch_m.items.items.index(mon_it)] = inf_it
        self.file.write_bytes(ch_m.to_bytes())
        inf_desc = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "uit"
        )
        self.assertEqual(inf_desc["quality"], "inferior")
        inf_opts = charview.item_options(self.mgr, self.who, inf_desc["key"])
        self.assertIn("Spirit", [w["name"] for w in inf_opts["runewords"]])
        inf_pv = self.mgr.run(
            "item_edit_preview",
            {
                "owner": self.who,
                "key": inf_desc["key"],
                "changes": {"fillers": spirit_runes},
            },
        )
        self.assertTrue(inf_pv["after"].get("runeword"))
        self.assertEqual(inf_pv["after"]["quality"], "inferior")

        # 4. Chat resolve._c_edit appends "-> Spirit" to the plan line
        from localedit.resolve import Resolver

        rv = Resolver(self.mgr)
        plan = rv.resolve(
            [{"do": "edit", "item": "monarch", "fill": ["tal", "thul", "ort", "amn"]}],
            self.who,
            "put tal thul ort amn in my monarch",
        )
        self.assertEqual(len(plan.steps), 1)
        self.assertIn("-> Spirit", plan.steps[0].line)

    def test_in_place_runeword_refuses_worn_and_merc_requirement_violations(self):
        from pd2save.ops import Refused

        # Low-level character wearing a 4os Crystal Sword (req lvl 0): socketing Spirit (req lvl 25) is refused
        for it in list(self.mgr.run("items", {"owner": self.who})["items"]):
            if it.get("mode") == MODE_EQUIPPED:
                self.mgr.run("item_remove", {"owner": self.who, "key": it["key"]})
        self.mgr.run("set_level", {"name": self.who, "level": 20})
        self.mgr.run("set_stats", {"name": self.who, "strength": 60})
        self.mgr.run(
            "item_add",
            {"owner": self.who, "where": "inventory", "code": "crs", "sockets": 4},
        )
        cs = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "crs"
        )
        self.mgr.run(
            "equip_item",
            {
                "name": self.who,
                "owner": self.who,
                "key": cs["key"],
                "slot": "right hand",
            },
        )
        worn_cs = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["where"] == "equipped right hand"
        )
        with self.assertRaises(Refused) as ctx:
            self.mgr.run(
                "item_edit",
                {
                    "owner": self.who,
                    "key": worn_cs["key"],
                    "changes": {"fillers": ["r07", "r10", "r09", "r11"]},
                },
            )
        self.assertIn("level", str(ctx.exception).lower())

        # Mercenary at level 20 wearing a 4os Voulge (req lvl 0): socketing Insight (req lvl 27) is refused
        act2 = next(x["id"] for x in self.view["mercenary"]["types"] if x["act"] == 2)
        self.mgr.run("set_mercenary", {"name": self.who, "type": act2, "level": 20})
        self.mgr.run(
            "item_add",
            {"owner": self.who, "where": "inventory", "code": "vou", "sockets": 4},
        )
        vou = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "vou"
        )
        self.mgr.run(
            "merc_equip", {"name": self.who, "owner": self.who, "key": vou["key"]}
        )
        merc_vou = next(
            i
            for i in self.post("/api/character", {"name": self.who})["view"][
                "mercenary"
            ]["items"]
            if i["code"] == "vou"
        )
        with self.assertRaises(Refused) as mctx:
            self.mgr.run(
                "item_edit",
                {
                    "owner": self.who,
                    "key": merc_vou["key"],
                    "merc": True,
                    "changes": {"fillers": ["r08", "r03", "r07", "r12"]},
                },
            )
        self.assertIn("level", str(mctx.exception).lower())

    def test_clear_runeword_hel_unsocketing_and_preview_pairing(self):
        from pd2save import forge as fg

        # Forge a Spirit in a Superior Ethereal Sacred Targe
        spirit_id = next(
            i
            for i, r in enumerate(TABLES.runes)
            if r.get("complete", "").strip() == "1"
            and fg.runeword_label(TABLES, r) == "Spirit"
            and fg.runeword_bases_ok(TABLES, r, "pab")
        )
        self.mgr.run(
            "forge_item",
            {
                "owner": self.who,
                "where": "stash",
                "spec": {
                    "quality": "runeword",
                    "id": spirit_id,
                    "base": "pab",
                    "ethereal": True,
                },
            },
        )
        rw = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "pab"
        )
        opts = charview.item_options(self.mgr, self.who, rw["key"])
        self.assertIs(opts["clear_runeword"], True)
        self.assertIs(opts["sockets"]["changeable"], False)
        self.assertIn("runeword", opts["sockets"]["why"])

        # Refuse combining clear_runeword with sockets, fillers, or rw rolls
        ch_obj = Character.parse(self.file.read_bytes(), TABLES)
        rw_it = next(x for x in ch_obj.items.items if x.code.strip() == "pab")
        rw_roll = next(r for r in opts["rolls"] if r["key"].startswith("r"))
        for bad in (
            {"clear_runeword": True, "sockets": 3},
            {"clear_runeword": True, "fillers": []},
            {"clear_runeword": True, "rolls": {rw_roll["key"]: rw_roll["min"]}},
        ):
            with self.assertRaises(itemedit.EditError):
                itemedit.plan(TABLES, rw_it, bad)

        # Verify durability clamping when clearing a runeword whose rw list added maxdurability%
        dur_pct_id = TABLES.stat("item_maxdurability_percent").id

        def boost_rw_dur(d):
            have = itemedit.stat_dict(d.rw)
            have[(dur_pct_id, 0)] = 50
            d.rw = itemedit.set_stats(TABLES, d.rw, have, d.cols)
            d.dur = itemedit._effective_maxdur(TABLES, d)

        rw_key = self._played(rw["key"], boost_rw_dur)
        ch_obj = Character.parse(self.file.read_bytes(), TABLES)
        rw_boosted = next(x for x in ch_obj.items.items if x.code.strip() == "pab")
        boosted_dec = itemedit.decode(rw_boosted, TABLES)
        cleared_plan = itemedit.plan(TABLES, rw_boosted, {"clear_runeword": True})
        self.assertLess(cleared_plan.dec.dur, boosted_dec.dur)
        self.assertEqual(
            cleared_plan.dec.dur, itemedit._effective_maxdur(TABLES, cleared_plan.dec)
        )
        self.assertFalse(any(r["key"].startswith("r") for r in cleared_plan.rolls))
        self.assertEqual(cleared_plan.removed, [])
        self.assertTrue(cleared_plan.options["sockets"]["changeable"])
        self.assertIs(cleared_plan.options["clear_runeword"], False)

        # Preview + Apply via CharacterTab: paired into 1 Changed card, runes destroyed, base intact
        out = self.change(self._edit(rw_key, {"clear_runeword": True}))
        self.assertIn(
            "runeword removed (sockets emptied, runes destroyed)", out["lines"][0]
        )
        ch = self._mine(out)
        self.assertEqual((ch["old"]["runeword"], ch["new"]["runeword"]), (True, False))
        self.assertEqual(ch["new"]["sockets"], 4)
        self.assertEqual(ch["new"]["socketed"], [])
        self.assertEqual(len(self.post("/api/apply", {"id": out["id"]})["done"]), 1)

        after_it = next(
            i
            for i in self.mgr.run("items", {"owner": self.who})["items"]
            if i["code"] == "pab"
        )
        self.assertFalse(after_it.get("runeword"))
        self.assertEqual(after_it["sockets"], 4)
        self.assertEqual(after_it.get("socketed", []), [])
        self.assertTrue(after_it.get("ethereal"))
        # Refuses clear_runeword on a non-runeword
        ch_now = Character.parse(self.file.read_bytes(), TABLES)
        plain_it = next(x for x in ch_now.items.items if x.code.strip() == "pab")
        with self.assertRaises(itemedit.EditError) as err:
            itemedit.plan(TABLES, plain_it, {"clear_runeword": True})
        self.assertIn("not a runeword", str(err.exception))

    def test_belt_capacity_moves_fill_rejuvs_and_clear(self):
        if not (names.TABLES_DIR / "Belts.txt").is_file():
            self.skipTest("the fixture lacks Belts.txt")
        v = self.view
        worn_belt = next(
            (i for i in v["items"] if i["mode"] == 1 and i["where"] == "equipped belt"),
            None,
        )
        expected_boxes = TABLES.belt_boxes(worn_belt["code"] if worn_belt else None)
        self.assertIsInstance(expected_boxes, int)
        self.assertEqual(v["belt_boxes"], expected_boxes)
        self.assertTrue(
            all(not i.get("beltable") for i in v["items"] if i["mode"] == 1)
        )

        # charview.check() validation for belt fill, belt clear, and forge_item
        fill_step = {
            "op": "item_add",
            "args": {"owner": self.who, "code": "rvl", "where": "belt", "fill": True},
        }
        clear_step = {
            "op": "items_remove_all",
            "args": {"owner": self.who, "where": "belt"},
        }
        self.assertEqual(
            charview.check([fill_step, clear_step]),
            [
                (fill_step["op"], fill_step["args"]),
                (clear_step["op"], clear_step["args"]),
            ],
        )
        self.assertEqual(
            charview.check(
                [
                    {
                        "op": "item_add",
                        "args": {
                            "owner": self.who,
                            "code": "rvl",
                            "where": "belt",
                            "fill": False,
                        },
                    }
                ]
            ),
            "item_add: fill is true without count",
        )
        self.assertEqual(
            charview.check(
                [
                    {
                        "op": "item_add",
                        "args": {
                            "owner": self.who,
                            "code": "rvl",
                            "where": "belt",
                            "fill": True,
                            "count": 2,
                        },
                    }
                ]
            ),
            "item_add: fill is true without count",
        )
        self.assertEqual(
            charview.check(
                [
                    {
                        "op": "forge_item",
                        "args": {
                            "owner": self.who,
                            "where": "belt",
                            "spec": {"quality": "normal", "base": "rvl"},
                        },
                    }
                ]
            ),
            "forge_item: where?",
        )

        # Clear any existing belt items in one write, then verify clearing an empty belt is refused
        if self.mgr.stored_items(self.who, "belt"):
            clr = self.change(clear_step)
            self.assertIn("Delete all ", clr["lines"][0])
            self.assertIn(f"{self.who}'s belt", clr["lines"][0])
            self.assertEqual(len(self.post("/api/apply", {"id": clr["id"]})["done"]), 1)
        self.assertEqual(self.mgr.stored_items(self.who, "belt"), [])
        self.assertIn("empty", self.change(clear_step)["error"].lower())

        # Add a beltable potion in inventory and verify beltable flag + move/copy into belt
        self.mgr.run(
            "item_add", {"owner": self.who, "code": "hp5", "where": "inventory"}
        )
        inv_hp = next(
            i
            for i in self.post("/api/character", {"name": self.who})["view"]["items"]
            if i["mode"] == 0 and i["code"] == "hp5"
        )
        self.assertIs(inv_hp.get("beltable"), True)

        mv = self.change(
            {
                "op": "item_move",
                "args": {"owner": self.who, "key": inv_hp["key"], "where": "belt"},
            }
        )
        self.assertEqual(len(self.post("/api/apply", {"id": mv["id"]})["done"]), 1)
        belt_items = [
            i
            for i in self.post("/api/character", {"name": self.who})["view"]["items"]
            if i["mode"] == 2
        ]
        self.assertEqual(len(belt_items), 1)
        self.assertEqual(belt_items[0]["code"], "hp5")
        self.assertIs(belt_items[0].get("beltable"), True)

        # Copy the belt potion into another belt slot
        cp = self.change(
            {
                "op": "item_copy",
                "args": {
                    "owner": self.who,
                    "key": belt_items[0]["key"],
                    "where": "belt",
                },
            }
        )
        self.assertEqual(len(self.post("/api/apply", {"id": cp["id"]})["done"]), 1)
        self.assertEqual(len(self.mgr.stored_items(self.who, "belt")), 2)

        # Refuse moving a non-beltable item into the belt
        non_belt = next(
            i
            for i in self.post("/api/character", {"name": self.who})["view"]["items"]
            if i["mode"] == 0 and not i.get("beltable")
        )
        bad_mv = self.change(
            {
                "op": "item_move",
                "args": {"owner": self.who, "key": non_belt["key"], "where": "belt"},
            }
        )
        self.assertIn("does not go in the belt", bad_mv["error"].lower())

        # One-press Full Rejuv belt fill fills the remaining slots in one write
        need = expected_boxes - 2
        rvl_name = names.base("rvl")
        filled = self.change(fill_step)
        self.assertEqual(
            filled["lines"][0],
            f"Fill {self.who}'s belt with {need} x {rvl_name}",
        )
        self.assertEqual(len(self.post("/api/apply", {"id": filled["id"]})["done"]), 1)
        full_belt = self.mgr.stored_items(self.who, "belt")
        self.assertEqual(len(full_belt), expected_boxes)
        self.assertEqual([it.x for it in full_belt], list(range(expected_boxes)))
        self.assertEqual(sum(1 for it in full_belt if it.code.strip() == "rvl"), need)

        # Full belt refuses both Fill Rejuvs and moving/copying another beltable item into it
        full_err = self.change(fill_step)
        self.assertIn(f"all {expected_boxes} slots full", full_err["error"])
        full_copy_err = self.change(
            {
                "op": "item_copy",
                "args": {
                    "owner": self.who,
                    "key": belt_items[0]["key"],
                    "where": "belt",
                },
            }
        )
        self.assertIn(f"all {expected_boxes} slots full", full_copy_err["error"])

        # Clear empties the entire belt in one write and one backup
        b_before = len(list(self.mgr.backup_dir.iterdir()))
        wipe_full = self.change(clear_step)
        self.assertEqual(
            wipe_full["lines"][0],
            f"Delete all {expected_boxes} items in {self.who}'s belt",
        )
        self.assertEqual(
            len(self.post("/api/apply", {"id": wipe_full["id"]})["done"]), 1
        )
        self.assertEqual(self.mgr.stored_items(self.who, "belt"), [])
        self.assertEqual(len(list(self.mgr.backup_dir.iterdir())), b_before + 1)

        # Bulk move from belt to inventory via op_items_move_all works in one write
        self.mgr.run(
            "item_add", {"owner": self.who, "code": "rvl", "where": "belt", "count": 2}
        )
        mv_all = self.mgr.run(
            "items_move_all",
            {"owner": self.who, "from_where": "belt", "where": "inventory"},
        )
        self.assertEqual(mv_all["moved"], 2)
        self.assertEqual(self.mgr.stored_items(self.who, "belt"), [])

        # Taking off the worn belt drops belt_boxes to the default (4 slots)
        if worn_belt:
            self.mgr.run(
                "item_move",
                {"owner": self.who, "key": worn_belt["key"], "where": "stash"},
            )
            bare_view = self.post("/api/character", {"name": self.who})["view"]
            self.assertEqual(bare_view["belt_boxes"], TABLES.belt_boxes(None))

    # ---- the Gear row: Perfect rolls and Min-max gear, one press each without the model (/api/minmax)
    def minmax(self, name, mode, steps=None, weapon_set=None):
        return self.post("/api/minmax", {"name": name, "mode": mode, "steps": steps or [],
                                         **({"weapon_set": weapon_set} if weapon_set else {})})

    def test_gear_perfect_rolls_is_one_step_tried_then_nothing_is_left(self):
        """Worn items, charms and the mercenary's gear in one minmax_apply step, tried as one line; pressed again
        on the tried copy, there is nothing left to raise."""
        who = "shteinburgstein"
        step = self.minmax(who, "perfect")["step"]
        self.assertEqual(step["op"], "minmax_apply")
        sts = step["args"]["steps"]
        self.assertTrue(any(st.get("merc") for st in sts) and any(not st.get("merc") for st in sts), sts)
        self.assertIsInstance(charview.check([step]), list)
        out = self.change_of(who, step)
        self.assertEqual(out["lines"], [f"{who}: perfect rolls on {len(sts)} items, mercenary included"])
        again = self.minmax(who, "perfect", [step])
        self.assertIn("already perfect", again.get("noop", ""), again)
        self.assertNotIn("step", again)

    def change_of(self, who, *steps):
        out = self.post("/api/change", {"name": who, "steps": list(steps)})
        self.assertNotIn("error", out)
        return out

    def test_gear_perfect_rolls_never_lowers_a_roll_or_guesses_one(self):
        """An older season's roll saved above its range (the worn umg's pierce 5, range 3-4) stays, and so does a
        roll whose value cannot be told (the mercenary's zvb max damage); a roll below its range is raised."""
        (self.save / "shteinburgstein.d2s").unlink()
        (self.save / "shtein1.d2s").rename(self.save / "ShteinBurgstein.d2s")
        who = "ShteinBurgstein"
        _, ch = self.mgr.load_char(who)
        umg = next(k for k, it in zip(item_keys(ch.items.items), ch.items.items)
                   if it.mode == MODE_EQUIPPED and it.code.strip() == "umg")
        zvb = next(k for k, it in zip(item_keys(ch.merc_items.items), ch.merc_items.items)
                   if it.mode == MODE_EQUIPPED and it.code.strip() == "zvb")
        sts = self.minmax(who, "perfect")["step"]["args"]["steps"]
        rolls = {(st["key"], bool(st.get("merc"))): st["changes"].get("rolls", {}) for st in sts}
        self.assertNotEqual(rolls.get((umg, False), {}).get("u6"), 4)
        self.assertNotIn("u6", rolls.get((umg, False), {}))
        self.assertIn("def", rolls[(umg, False)])   # its defense, saved below its range, is raised
        self.assertNotIn("u6", rolls.get((zvb, True), {}))

    def test_gear_perfect_rolls_with_nothing_to_change_says_so(self):
        p, ch = self.mgr.load_char(self.name)   # eeeee: no charms and no mercenary; its worn items taken off
        ch.items.items[:] = [it for it in ch.items.items if it.mode != MODE_EQUIPPED]
        p.write_bytes(ch.to_bytes())
        self.char()
        r = self.minmax(self.name, "perfect")
        self.assertTrue(r.get("noop", "").startswith("Nothing worn"), r)

    def test_gear_min_max_needs_skills_and_plans_with_them(self):
        r = self.minmax(self.name, "minmax", weapon_set=1)
        self.assertTrue(r.get("error", "").startswith("Put points into your main skill"), r)
        who = "Phasinghydravid"
        step = self.minmax(who, "minmax", weapon_set=1)["step"]
        self.assertEqual(step["op"], "minmax_apply")
        self.assertIsInstance(charview.check([step]), list)
        n = len(step["args"]["steps"])
        line = self.change_of(who, step)["lines"][0]
        self.assertTrue(line.startswith(f"{who}: min-max {charview._items_n(n)} ("), line)
        self.assertEqual(self.file.read_bytes(), self.before)   # tried on a copy: nothing written

    def test_gear_steps_are_checked_before_they_run(self):
        ok = {"key": "abc", "changes": {"perfect": True}}

        def check(steps):
            return charview.check([{"op": "minmax_apply", "args": {"name": self.name, "steps": steps}}])
        self.assertIsInstance(check([ok]), list)
        jewel = {"quality": "magic", "base": "jew", "prefixes": [1]}   # a jewel made new, as the planner gives it
        self.assertIsInstance(check([{"key": "abc", "changes": {"fillers": [jewel], "unsocket_to": "stash"}}]), list)
        for steps in ([], [ok] * (MINMAX_MAX_STEPS + 1), [{**ok, "slot": "head"}], [{**ok, "merc": 1}],
                      [{"key": "abc", "changes": {"perfect": ["u1"]}}]):
            self.assertIsInstance(check(steps), str, steps)
        self.assertIn("error", self.minmax(self.name, "perfect",
                                           [{"op": "minmax_apply", "args": {"name": self.name, "steps": []}}]))
        self.assertIn("error", self.minmax(self.name, "both"))

    def test_the_view_counts_inventory_charms(self):
        who = "shteinburgstein"
        _, ch = self.mgr.load_char(who)
        n = sum(1 for it in ch.items.items
                if it.mode == MODE_STORED and it.page == PAGE_INVENTORY and TABLES.is_type(it.code, "char"))
        self.assertGreater(n, 0)
        self.assertEqual(charview.view(self.mgr, who)["charms"], n)
        self.assertEqual(self.view["charms"], 3)   # PaladinHammerdi's three


class Updating(unittest.TestCase):
    """localedit/update.py (D-owner-2026-12-04-localedit.17): only the release's own installer, only when its
    checksum matches."""

    REL = {"tag_name": "v9.0.0", "html_url": "https://github.com/spzz10/bisburg/releases/tag/v9.0.0", "assets": [
        {"name": "BISburg-Setup-9.0.0.exe", "size": 6,
         "browser_download_url": "https://github.com/spzz10/bisburg/releases/download/v9.0.0/BISburg-Setup-9.0.0.exe"},
        {"name": "BISburg-Setup-9.0.0.exe.sha256", "size": 90,
         "browser_download_url": "https://github.com/spzz10/bisburg/releases/download/v9.0.0/BISburg-Setup-9.0.0.exe.sha256"},
        {"name": "Other.exe", "size": 1, "browser_download_url": "https://example.com/Other.exe"}]}

    def fake(self, files):
        import io
        from contextlib import contextmanager

        @contextmanager
        def urlopen(req, timeout=None):
            url = req.full_url if hasattr(req, "full_url") else req
            body = files[url]
            yield io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        return urlopen

    def run_install(self, exe: bytes, sha: str):
        import tempfile
        from unittest import mock

        from localedit import update

        class Now:                       # the download thread, run at once
            def __init__(self, target, args=(), daemon=None):
                self.go = lambda: target(*args)

            def start(self):
                self.go()

        base = "https://github.com/spzz10/bisburg/releases/download/v9.0.0/BISburg-Setup-9.0.0.exe"
        files = {update.API: self.REL, base: exe, base + ".sha256": f"{sha}  BISburg-Setup-9.0.0.exe\n".encode()}
        u = update.Updates()
        stopped = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(update.urllib.request, "urlopen", self.fake(files)), \
                mock.patch.object(update.winsys, "WINDOWS", True), mock.patch.object(update.subprocess, "Popen") as run, \
                mock.patch.object(update.threading, "Thread", Now), mock.patch.object(update.time, "sleep"):
            u._check()
            self.assertTrue(u.available())
            self.assertEqual(u.asset["name"], "BISburg-Setup-9.0.0.exe")
            self.assertEqual(u.install(Path(d), lambda: stopped.append(1)), {"ok": True})
            left = sorted(p.name for p in (Path(d) / "updates").iterdir())
        return u, run, stopped, left

    def test_installs_the_matching_installer_then_stops(self):
        import hashlib
        u, run, stopped, left = self.run_install(b"setup!", hashlib.sha256(b"setup!").hexdigest())
        self.assertEqual((u.state, u.error), ("installing", ""))
        self.assertTrue(run.called and "/SILENT" in run.call_args[0][0])
        self.assertEqual(stopped, [1])
        self.assertEqual(left, ["BISburg-Setup-9.0.0.exe"])

    def test_a_wrong_checksum_runs_nothing(self):
        u, run, stopped, left = self.run_install(b"tampered", "0" * 64)
        self.assertEqual(u.state, "error")
        self.assertIn("checksum", u.error)
        self.assertFalse(run.called)
        self.assertEqual((stopped, left), ([], []))

    def test_versions_compare_as_numbers(self):
        from localedit.update import vtuple
        self.assertGreater(vtuple("0.10.0"), vtuple("0.9.9"))
        self.assertEqual(vtuple("v0.2.0"), (0, 2, 0))


class StatPools(Sandbox):
    """Raising Vitality or Energy moves max life, stamina and mana the way the game's stat points do."""

    def pools(self):
        c = self.mgr.load_char(self.name)[1]
        return {k: c.get_stat(k) for k in ("maxhp", "hitpoints", "maxstamina", "maxmana", "mana", "vitality", "energy")}

    def per(self):
        cs = self.mgr.load_char(self.name)[1]
        cs = cs.tables.charstat(cs.class_id)
        return {k: int(cs[k] or 0) for k in ("LifePerVitality", "StaminaPerVitality", "ManaPerMagic")}

    def test_a_raise_moves_the_maxes_by_the_class_rate(self):
        a, per = self.pools(), self.per()
        self.mgr.run("set_stats", {"name": self.name, "vitality": a["vitality"] + 8, "energy": a["energy"] + 8})
        b = self.pools()
        self.assertEqual(b["maxhp"] - a["maxhp"], 8 * per["LifePerVitality"] / 4)
        self.assertEqual(b["maxstamina"] - a["maxstamina"], 8 * per["StaminaPerVitality"] / 4)
        self.assertEqual(b["maxmana"] - a["maxmana"], 8 * per["ManaPerMagic"] / 4)

    def test_a_raise_after_a_lowering_gives_back_what_it_took(self):
        a = self.pools()
        self.mgr.run("set_stats", {"name": self.name, "vitality": a["vitality"] + 5})
        up = self.pools()["maxhp"]
        self.mgr.run("respec", {"name": self.name, "lower": {"vitality": 5}})
        self.assertEqual(self.pools()["maxhp"], a["maxhp"])
        self.mgr.run("set_stats", {"name": self.name, "vitality": a["vitality"] + 5})
        self.assertEqual(self.pools()["maxhp"], up)

    def test_a_raise_never_lowers_a_current_value_above_the_base_max(self):
        a = self.pools()
        self.mgr.run("set_stats", {"name": self.name, "mana": a["maxmana"] + 500})
        self.mgr.run("set_stats", {"name": self.name, "energy": a["energy"] + 1})
        self.assertGreaterEqual(self.pools()["mana"], a["maxmana"] + 500)

    def test_hitpoints_alone_does_not_stop_the_max_moving(self):
        a = self.pools()
        self.mgr.run("set_stats", {"name": self.name, "vitality": a["vitality"] + 4, "hitpoints": 5})
        b = self.pools()
        self.assertEqual(b["hitpoints"], 5)
        self.assertGreater(b["maxhp"], a["maxhp"])

    def test_more_life_than_a_save_holds_is_refused_in_words(self):
        a = self.pools()
        self.mgr.run("set_stats", {"name": self.name, "maxhp": 8000})
        with self.assertRaises(Refused) as cm:
            self.mgr.run("set_stats", {"name": self.name, "vitality": a["vitality"] + 200})
        self.assertIn("8,191", str(cm.exception))

    def test_the_plan_line_names_the_life_change(self):
        a = self.pools()
        said = describe(self.mgr, "set_stats", {"name": self.name, "vitality": a["vitality"] + 8})
        self.assertRegex(said, r"max life \d+ -> \d+")


class Revive(Sandbox):
    """A dead hardcore character is made playable again: only the died bit changes, current pools = maxes."""

    def test_revive_a_dead_hardcore_character(self):
        p, ch = self.mgr.load_char(self.name)
        ch.prefix[OFF_STATUS] = 0x2C
        ch._set_raw("maxhp", 0x3740)
        ch._set_raw("hitpoints", 0)
        p.write_bytes(ch.to_bytes())
        step = {"op": "revive_character", "args": {"name": self.name}}
        self.assertEqual(charview.check([step]), [("revive_character", {"name": self.name})])
        bad = {"op": "revive_character", "args": {"name": self.name, "extra": 1}}
        self.assertIn("revive_character: unknown field", charview.check([bad]))
        self.mgr.run("revive_character", {"name": self.name})
        c = self.char()
        self.assertEqual(c.prefix[OFF_STATUS], 0x24)
        self.assertEqual(c._raw("hitpoints"), 0x3740)
        self.assertEqual(c._raw("maxhp"), 0x3740)
        self.assertEqual(c._raw("mana"), c._raw("maxmana"))
        self.assertEqual(c._raw("stamina"), c._raw("maxstamina"))
        with self.assertRaises(Refused) as r:
            self.mgr.run("revive_character", {"name": self.name})
        self.assertIn("is not dead", str(r.exception))

    def test_softcore_is_refused(self):
        with self.assertRaises(Refused) as r:
            self.mgr.run("revive_character", {"name": self.name})
        self.assertIn("only a hardcore character stays dead", str(r.exception))


class Corpse(Sandbox):
    """What a character wore when it died lies on its corpse: shown, and taken back onto its slots (wearing nothing
    now) or into the inventory or stash. No test save has a corpse, so one is written here."""

    who = "PaladinHammerdi"
    HEAD = bytes(range(1, 13))  # a corpse's 12 header bytes, kept as they are

    def die(self, keep: int = 0) -> None:
        """The worn items (but the first `keep`) go onto one corpse, as the game writes a death."""
        self.file = self.save / f"{self.who}.d2s"
        self.alive = Character.parse(self.file.read_bytes(), TABLES)
        ch = Character.parse(self.file.read_bytes(), TABLES)
        lost = [i for i in ch.items.items if i.mode == MODE_EQUIPPED][keep:]
        ch.items.items[:] = [i for i in ch.items.items if all(i is not o for o in lost)]
        self.assertEqual(ch.after_items[:4], b"JM\x00\x00")
        ch.after_items = (
            b"JM\x01\x00"
            + self.HEAD
            + ItemList(b"JM", lost).to_bytes()
            + ch.after_items[4:]
        )
        self.file.write_bytes(ch.to_bytes())
        self.n = len(lost)

    def test_the_view_reports_the_corpse_and_its_count(self):
        self.die()
        v = charview.view(self.mgr, self.who)
        self.assertEqual(
            (v["corpse"]["count"], len(v["corpse"]["names"])), (self.n, min(self.n, 12))
        )
        self.assertEqual(
            [i for i in v["items"] if i["where"].startswith("equipped")], []
        )
        self.assertNotIn("corpse", charview.view(self.mgr, self.name))
        self.assertNotIn(
            "corpse", self.mgr.run("show", {"name": self.name, "section": "all"})
        )

    def test_corpse_items_go_back_on_their_slots_when_nothing_is_worn(self):
        self.die()
        res = self.mgr.run("corpse_take", {"name": self.who})
        c = self.char(self.who)
        self.assertEqual(
            (len(res["worn"]), res["stored"], res["left"]), (self.n, [], 0)
        )
        self.assertEqual((c.after_items[:4], c.corpses.items), (b"JM\x00\x00", []))
        self.assertEqual(
            sorted(i.to_bytes() for i in c.items.items),
            sorted(i.to_bytes() for i in self.alive.items.items),
        )
        self.assertEqual(c.merc_items.to_bytes(), self.alive.merc_items.to_bytes())
        with self.assertRaises(Refused) as r:
            self.mgr.run("corpse_take", {"name": self.who})
        self.assertIn("no items lying on a corpse", str(r.exception))

    def test_a_mercenary_change_after_a_corpse_take_still_works(self):
        self.die()
        ch = Character.parse(
            self.file.read_bytes(), TABLES
        )  # the same object: fewer corpse items, then the merc's
        ch.set_corpse_items(ch.corpses.items[:3])
        ch.set_merc_items(ch.merc_items.items[:2])
        back = Character.parse(ch.to_bytes(), TABLES)
        self.assertEqual(
            (len(back.corpses.items), len(back.merc_items.items), back.corpse_heads),
            (3, 2, [self.HEAD]),
        )
        self.assertEqual(
            (back.to_bytes(), back.pd_tail), (ch.to_bytes(), self.alive.pd_tail)
        )
        self.mgr.run("corpse_take", {"name": self.who})
        slot = self.mgr.run("show", {"name": self.who, "section": "mercenary"})[
            "mercenary"
        ]["items"][0]["where"]
        self.mgr.run(
            "merc_unequip",
            {"name": self.who, "slot": slot.split(" ", 1)[1], "where": "stash"},
        )
        c = self.char(self.who)
        self.assertEqual(len(c.merc_items.items), len(self.alive.merc_items.items) - 1)
        self.assertEqual(len(c.items.items), len(self.alive.items.items) + 1)

    def test_corpse_items_go_to_the_inventory_or_stash_when_something_is_worn(self):
        self.die(keep=1)
        self.assertIn(
            "because it wears other items now",
            describe(self.mgr, "corpse_take", {"name": self.who}),
        )
        res = self.mgr.run("corpse_take", {"name": self.who})
        c = self.char(self.who)
        self.assertEqual(
            (res["worn"], len(res["stored"]), res["left"]), ([], self.n, 0)
        )
        self.assertLessEqual({x["to"] for x in res["stored"]}, {"inventory", "stash"})
        self.assertEqual(sum(i.mode == MODE_EQUIPPED for i in c.items.items), 1)
        self.assertEqual(
            (len(c.items.items), c.corpses.items), (len(self.alive.items.items), [])
        )

    def test_corpse_items_without_room_stay_on_the_corpse(self):
        self.die(keep=1)
        for where in ("inventory", "stash"):
            self.mgr.run(
                "item_add",
                {"owner": self.who, "code": "rvl", "where": where, "fill": True},
            )
        full = self.file.read_bytes()
        with self.assertRaises(Refused) as r:
            self.mgr.run("corpse_take", {"name": self.who})
        self.assertIn("make room in the inventory or stash", str(r.exception))
        self.assertEqual(self.file.read_bytes(), full)
        with self.assertRaises(
            Refused
        ) as r:  # the plan line refuses as the operation does
            describe(self.mgr, "corpse_take", {"name": self.who})
        self.assertIn("make room in the inventory or stash", str(r.exception))
        ch = Character.parse(
            full, TABLES
        )  # one free cell: one ring or amulet fits, the rest stays
        ch.items.items.remove(
            next(
                i
                for i in ch.items.items
                if i.code.strip() == "rvl" and i.page == PAGE_INVENTORY
            )
        )
        self.file.write_bytes(ch.to_bytes())
        plan = rehearse.rehearse_steps(
            self.mgr,
            charview.check([{"op": "corpse_take", "args": {"name": self.who}}]),
            describe,
            lambda sb: charview.view(sb, self.who),
        )
        self.assertIn(
            "1 item taken back from its corpse, into the inventory because it wears other items now "
            f"({self.n - 1} without room left on the corpse)",
            plan.steps[0].line,
        )
        self.assertEqual(plan.view["corpse"]["count"], self.n - 1)
        res = self.mgr.run("corpse_take", {"name": self.who})
        c = self.char(self.who)
        self.assertEqual(
            (res["worn"], len(res["stored"]), res["left"]), ([], 1, self.n - 1)
        )
        self.assertEqual(
            (len(c.corpses.items), c.corpse_heads), (self.n - 1, [self.HEAD])
        )
        self.assertEqual(c.merc_items.to_bytes(), self.alive.merc_items.to_bytes())

    def test_corpse_hands_that_cannot_be_held_together_are_not_both_worn(self):
        self.die()
        ch = Character.parse(self.file.read_bytes(), TABLES)
        shield = next(i for i in ch.corpses.items if i.location == 5)
        maul = build_item(
            TABLES, "mau", guid=7
        )  # two-handed, on corpse 1; the shield on corpse 2
        maul.set_position(MODE_EQUIPPED, 4, 0, 0, 0)
        two = b"".join(
            self.HEAD + ItemList(b"JM", [i]).to_bytes() for i in (maul, shield)
        )
        ch.after_items = b"JM\x02\x00" + two + ch.after_items[ch.corpse_end :]
        self.file.write_bytes(ch.to_bytes())
        self.assertEqual(len(self.char(self.who).corpse_heads), 2)
        said = describe(self.mgr, "corpse_take", {"name": self.who})
        self.assertIn(
            "2 items taken back from its corpse: 1 worn again, 1 into the inventory",
            said,
        )
        res = self.mgr.run("corpse_take", {"name": self.who})
        c = self.char(self.who)
        worn = [
            (i.code.strip(), i.location)
            for i in c.items.items
            if i.mode == MODE_EQUIPPED
        ]
        self.assertEqual((worn, len(res["worn"]), res["left"]), ([("mau", 4)], 1, 0))
        self.assertEqual(
            ([x["to"] for x in res["stored"]], c.corpses.items), (["inventory"], [])
        )

    def test_the_corpse_step_is_accepted_and_previewed_as_moved(self):
        self.die()
        step = {"op": "corpse_take", "args": {"name": self.who}}
        self.assertEqual(charview.check([step]), [("corpse_take", {"name": self.who})])
        plan = rehearse.rehearse_steps(
            self.mgr,
            charview.check([step]),
            describe,
            lambda sb: charview.view(sb, self.who),
        )
        self.assertIn(
            f"{self.n} items taken back from its corpse, worn again", plan.steps[0].line
        )
        mine = next(d for d in plan.details if d["who"] == self.who)
        self.assertEqual(
            (len(mine["moved"]), mine["added"], mine["removed"]), (self.n, [], [])
        )
        self.assertTrue(all(m["from"] == "corpse " + m["to"] for m in mine["moved"]))
        self.assertNotIn("corpse", plan.view)


REAL_REPLACE = os.replace   # captured before any test patches it


class StashCounters(Sandbox):
    """Items moved both ways between the grids and the shared stash's counters (stash_take, stash_put): a take
    makes ONE item and drops its counter by one, a put adds an item's whole quantity, all or nothing at the stash's
    own counter_max, and a refusal writes nothing. The Sandbox stash is format 2 (65,535 a counter); the Season 14
    one (9,999) is copied in where its cap or its map counters matter."""

    def files(self, who: str | None = None) -> tuple[bytes, bytes]:
        return (self.save / f"{who or self.name}.d2s").read_bytes(), (self.save / STASH.name).read_bytes()

    def counters(self, **counts) -> None:
        self.mgr.run("stash_counters", {"counts": counts})

    def count(self, code: str) -> int:
        return assert_clean(self, self.save / STASH.name).currency()[code]

    @staticmethod
    def item(items, key: str):
        return next(o for o, k in zip(items, item_keys(items)) if k == key)

    def add(self, code: str, **kw) -> str:
        return self.mgr.run("item_add", {"owner": self.name, "code": code, **kw})["added"][0]

    def take(self, code: str = "r30", **kw) -> str:
        return self.mgr.run("stash_take", {"owner": self.name, "code": code, "where": "inventory", **kw})["item"]

    def use_s14_stash(self) -> None:
        (self.save / STASH.name).write_bytes((names.FIX / "saves_game_s14" / "pd2_shared.stash").read_bytes())

    def test_take_into_inventory_makes_one_and_pays_one(self):
        self.counters(r30=5)
        res = self.mgr.run("stash_take", {"owner": self.name, "code": "r30", "where": "inventory"})
        self.assertEqual(sorted(res["files"]), sorted([f"{self.name}.d2s", STASH.name]))
        it = self.item(self.char().items.items, res["item"])
        # a Season 14 rune stacks to 50: the take makes a stack of one, never build_item's full stack
        self.assertEqual((it.code.strip(), it.mode, it.page, it.quantity), ("r30", MODE_STORED, PAGE_INVENTORY, 1))
        self.assertEqual((res["old"], res["new"], self.count("r30")), (5, 4, 4))

    def test_take_into_a_shared_tab_writes_only_the_stash(self):
        self.counters(r30=3)
        char_before = self.files()[0]
        res = self.mgr.run("stash_take", {"owner": "shared", "code": "r30", "where": "shared:2"})
        self.assertEqual(res["files"], [STASH.name])
        st = assert_clean(self, self.save / STASH.name)
        it = self.item(st.items.items, res["item"])
        self.assertEqual((it.code.strip(), it.mode, it.location, it.quantity), ("r30", MODE_STORED, 2, 1))
        self.assertEqual(st.currency()["r30"], 2)
        # and back onto the counter from the tab: the same one file
        back = self.mgr.run("stash_put", {"owner": "shared", "key": res["item"]})
        self.assertEqual((back["files"], back["changes"]), ([STASH.name], {"r30": [2, 3]}))
        self.assertNotIn(res["item"], item_keys(assert_clean(self, self.save / STASH.name).items.items))
        self.assertEqual(self.files()[0], char_before)

    def test_take_refusals_write_nothing(self):
        self.counters(r30=2, r31=0)
        before = self.files()
        for args, words in (
                ({"owner": self.name, "code": "r30", "where": "inventory", "hardcore": True},
                 "a softcore character uses the softcore shared stash"),
                ({"owner": self.name, "code": "r30", "where": "shared:1"}, "shared-stash tabs are only in the shared stash"),
                ({"owner": self.name, "code": "r31", "where": "inventory"}, "counter of that item is 0"),
                ({"owner": "hc shared", "code": "r30", "where": "shared:1"}, "a tab of that same shared stash")):
            with self.subTest(args=args):
                with self.assertRaisesRegex(Refused, words):
                    self.mgr.run("stash_take", args)
                self.assertEqual(self.files(), before)
        self.assertFalse((self.save / HC_STASH_FILE).exists())

    def test_put_adds_the_whole_quantity_and_removes_the_item(self):
        self.counters(r30=5, r01=10)
        took = self.take()
        res = self.mgr.run("stash_put", {"owner": self.name, "key": took})
        self.assertEqual((res["changes"], res["deposited"], res["added"]), ({"r30": [4, 5]}, 1, 1))
        self.assertNotIn(took, item_keys(self.char().items.items))
        self.assertEqual(self.count("r30"), 5)
        stack = self.add("r01", quantity=7)
        self.assertEqual(self.item(self.char().items.items, stack).quantity, 7)
        res = self.mgr.run("stash_put", {"owner": self.name, "key": stack})
        self.assertEqual((res["changes"], res["added"]), ({"r01": [10, 17]}, 7))
        self.assertNotIn(stack, item_keys(self.char().items.items))
        if TABLES.item("r01s") is not None:   # an old rune stack item goes onto its single rune's counter
            old = self.add("r01s", quantity=3)
            res = self.mgr.run("stash_put", {"owner": self.name, "key": old})
            self.assertEqual((res["changes"], res["added"]), ({"r01": [17, 20]}, 3))
            self.assertNotIn(old, item_keys(self.char().items.items))
        assert_clean(self, self.save / STASH.name)

    def test_put_refuses_items_with_no_counter_or_with_stats(self):
        cap = self.add("cap")
        before = self.files()
        with self.assertRaisesRegex(Refused, "that item has no counter in the shared stash"):
            self.mgr.run("stash_put", {"owner": self.name, "key": cap})
        self.assertEqual(self.files(), before)
        # an ethereal rune: a counted code, but never flattened into a number
        self.counters(r30=1)
        took = self.take()
        p, ch = self.mgr.load_char(self.name)
        set_bits(self.item(ch.items.items, took).raw, OFF_FLAGS + FLAG_ETHEREAL, 1, 1)
        p.write_bytes(ch.to_bytes())
        items = self.char().items.items
        eth = next(k for o, k in zip(items, item_keys(items)) if o.code.strip() == "r30" and o.flag(FLAG_ETHEREAL))
        before = self.files()
        with self.assertRaisesRegex(Refused, "has no counter"):
            self.mgr.run("stash_put", {"owner": self.name, "key": eth})
        self.assertEqual(self.files(), before)
        # a rare map with rolled stats, though the Season 14 stash has a counter for its map
        self.use_s14_stash()
        who = "PaladinHammerdi"
        self.assertTrue(self.mgr.load_stash()[1].has_counter("t35"))
        items = self.char(who).items.items
        rare = next(k for o, k in zip(items, item_keys(items)) if o.code.strip() == "t35" and o.stats)
        before = self.files(who)
        with self.assertRaisesRegex(Refused, "has no counter"):
            self.mgr.run("stash_put", {"owner": who, "key": rare})
        self.assertEqual(self.files(who), before)

    def test_sweep_moves_only_counted_items(self):
        self.counters(r30=2, r01=0)
        self.add("r01", quantity=7)
        self.add("cap")
        self.take()

        def inv():
            return [(o.code.strip(), o.x, o.y) for o in self.char().items.items
                    if o.mode == MODE_STORED and o.page == PAGE_INVENTORY]

        before = inv()
        counted = [x for x in before if x[0] in ("r01", "r30")]
        self.assertEqual(len(counted), 2)
        res = self.mgr.run("stash_put", {"owner": self.name, "from_where": "inventory"})
        self.assertEqual(res["changes"], {"r01": [0, 7], "r30": [1, 2]})
        self.assertEqual((res["deposited"], res["kept"]), (2, len(before) - 2))
        self.assertEqual(inv(), [x for x in before if x not in counted])   # the rest stays where it was
        self.assertIn("cap", [c for c, _, _ in inv()])
        with self.assertRaisesRegex(Refused, "nothing there goes on a shared-stash counter"):
            self.mgr.run("stash_put", {"owner": self.name, "from_where": "inventory"})

    def test_overflow_is_refused_whole_and_named(self):
        for s14 in (False, True):
            with self.subTest(s14=s14):
                if s14:
                    self.use_s14_stash()
                top = self.mgr.load_stash()[1].counter_max()
                self.assertEqual(top, 9999 if s14 else 65535)
                self.counters(r01=top - 3)
                stack = self.add("r01", quantity=7)
                before = self.files()
                for step in ({"owner": self.name, "key": stack}, {"owner": self.name, "from_where": "inventory"}):
                    with self.assertRaises(Refused) as r:
                        self.mgr.run("stash_put", step)
                    msg = str(r.exception)
                    for words in (names.base("r01"), f"holds {top - 3:,}", f"stops at {top:,}", "adding 7"):
                        self.assertIn(words, msg)
                    self.assertEqual(self.files(), before)
                    with self.assertRaises(Refused) as d:   # the plan line refuses in the same words
                        describe(self.mgr, "stash_put", step)
                    self.assertEqual(str(d.exception), msg)
                self.assertEqual(self.count("r01"), top - 3)
                self.assertIn(stack, item_keys(self.char().items.items))
                self.mgr.run("item_remove", {"owner": self.name, "key": stack})

    def test_view_marks_counted_items_and_steps_are_checked_and_worded(self):
        self.counters(r01=0, r30=2)
        stack, cap = self.add("r01", quantity=7), self.add("cap")
        tab = self.mgr.run("stash_take", {"owner": "shared", "code": "r30", "where": "shared:1"})["item"]
        v = charview.view(self.mgr, self.name)
        by = {d["key"]: d for d in v["items"]}
        self.assertEqual((by[stack]["counter"], by[stack]["counter_qty"]), ("r01", 7))
        self.assertNotIn("counter", by[cap])
        on_tab = {d["key"]: d for d in v["stash"]["items"]}[tab]
        self.assertEqual((on_tab["counter"], on_tab["counter_qty"]), ("r30", 1))
        ok = [{"op": "stash_take", "args": {"owner": self.name, "code": "r30", "where": "inventory"}},
              {"op": "stash_put", "args": {"owner": self.name, "key": stack}},
              {"op": "stash_put", "args": {"owner": self.name, "from_where": "inventory"}}]
        self.assertEqual(charview.check(ok), [(s["op"], s["args"]) for s in ok])
        for bad in ({"owner": self.name}, {"owner": self.name, "key": stack, "from_where": "inventory"},
                    {"owner": self.name, "from_where": "belt"}):
            self.assertEqual(charview.check([{"op": "stash_put", "args": bad}]), "stash_put: one item or one grid")
        self.assertEqual(charview.check([{"op": "stash_take", "args": {"owner": self.name, "code": "r30", "where": "belt"}}]),
                         "stash_take: which counter, and where?")
        r01 = names.base("r01")
        self.assertEqual(describe(self.mgr, "stash_put", {"owner": self.name, "key": stack}),
                         f"Put {r01} (x7) (inventory ({by[stack]['x']},{by[stack]['y']}) of {self.name}) onto the shared "
                         f"stash's {r01} counter (0 -> 7)")
        self.assertIn(f"Take 1 {names.base('r30')} from the shared stash's counter (1 -> 0) into shared stash tab 3",
                      describe(self.mgr, "stash_take", {"owner": "shared", "code": "r30", "where": "shared:3"}))


class CommitRollback(Sandbox):
    """A save write that fails half-way: a briefly locked file is tried again, a failed second file puts the first
    back as it was, and a first file that cannot be put back is reported (PartlyWritten), never hidden."""

    def setUp(self):
        super().setUp()
        self.waits: list[float] = []
        self.mgr.sleep = self.waits.append   # no real waiting
        self.char_path = self.save / f"{self.name}.d2s"
        self.stash_path = self.save / STASH.name
        self.before = self.char_path.read_bytes()

    def replacing(self, fail):
        """os.replace raising what fail(src name, dst name) returns, and the real replace when it returns None."""
        def fake(src, dst, *a, **kw):
            err = fail(Path(src).name, Path(dst).name)
            if err:
                raise err
            return REAL_REPLACE(src, dst, *a, **kw)
        return mock.patch("pd2save.ops.os.replace", side_effect=fake)

    def two_files(self) -> list:
        ch = Character.parse(self.before, TABLES)
        ch.set_stat("gold", ch.get_stat("gold") + 1234)
        return [(self.char_path, ch.to_bytes()), (self.stash_path, self.stash_path.read_bytes())]

    def tmp_left(self) -> list:
        return list(self.save.glob("*.pd2save-tmp"))

    def test_a_briefly_locked_file_is_tried_again(self):
        tries = []

        def fail(src, dst):
            if dst == self.char_path.name:
                tries.append(src)
                return PermissionError(errno.EACCES, "locked") if len(tries) <= 2 else None
        gold = Character.parse(self.before, TABLES).get_stat("gold") + 1234
        with self.replacing(fail):
            self.mgr.run("set_gold", {"name": self.name, "gold": gold})
        self.assertEqual(self.waits, [0.05, 0.1])
        self.assertEqual(self.char().get_stat("gold"), gold)
        self.assertEqual(self.tmp_left(), [])

    def test_a_failed_second_file_puts_the_first_back(self):
        full = OSError(errno.ENOSPC, "full")
        with self.replacing(lambda src, dst: full if dst == self.stash_path.name else None):
            with self.assertRaises(OSError) as r:
                self.mgr._commit(self.two_files(), "test", {})
        self.assertIs(r.exception, full)
        self.assertEqual(self.waits, [])   # a full disk is never tried again
        self.assertEqual(self.char_path.read_bytes(), self.before)
        self.assertEqual(self.tmp_left(), [])

    def test_undo_files_are_checked_before_anything_is_written(self):
        bid = self.mgr.run("set_gold", {"name": self.name, "gold": 7})["backup"]
        now, dirs = self.char_path.read_bytes(), sorted(self.mgr.backup_dir.iterdir())
        ok = {self.char_path.name: bid}
        for extra, why in (({"files": [self.char_path.name]}, "1 to 64"), ({"files": {}}, "1 to 64"),
                           ({"files": {"../" + self.char_path.name: bid}}, "bad file"),
                           ({"files": {"x/" + STASH.name: bid}}, "bad file"),
                           ({"files": {self.char_path.name: "../" + bid}}, "no backup"),
                           ({"files": {self.char_path.name: "nope"}}, "no backup"),
                           ({"files": ok, "whole": True}, "only one of"),
                           ({"files": ok, "group": "abcdef12"}, "only one of")):
            with self.assertRaisesRegex(Refused, why, msg=extra):
                self.mgr.run("restore", {"name": self.name, "backup": bid, **extra})
        self.assertEqual((self.char_path.read_bytes(), sorted(self.mgr.backup_dir.iterdir())), (now, dirs))

    def test_a_rollback_that_fails_is_reported_not_hidden(self):
        full, onto_char = OSError(errno.ENOSPC, "full"), []

        def fail(src, dst):
            if dst == self.stash_path.name:
                return full
            if dst == self.char_path.name and src.startswith("." + self.char_path.name):
                onto_char.append(src)
                return PermissionError(errno.EACCES, "locked") if len(onto_char) > 1 else None   # 1st: the write
        with self.replacing(fail):
            with self.assertRaises(PartlyWritten) as r:
                self.mgr._commit(self.two_files(), "test", {})
        e = r.exception
        self.assertEqual(e.files, [self.char_path.name])
        self.assertIs(e.cause, full)
        self.assertEqual((self.mgr.backup_dir / e.backup / self.char_path.name).read_bytes(), self.before)
        self.assertNotEqual(self.char_path.read_bytes(), self.before)   # it kept the change, and says so
        self.assertNotIn("/", str(e))
        self.assertNotIn("\\", str(e))
        self.assertIn(self.char_path.name, str(e))
        self.assertEqual(self.waits, [0.05, 0.1, 0.2, 0.4])   # the putting back was tried 5 times
        self.assertEqual(self.tmp_left(), [])

    # a whole grid moved or deleted at once: one write, one backup, all or nothing
    def folders(self) -> list:
        return (
            sorted(self.mgr.backup_dir.iterdir())
            if self.mgr.backup_dir.is_dir()
            else []
        )

    def test_a_whole_inventory_moves_to_a_shared_tab_and_back_in_one_write(self):
        w, mgr = "PaladinHammerdi", self.mgr
        inv = mgr.stored_items(w, "inventory")
        self.assertEqual((len(inv), [i.code.strip() for i in inv].count("box")), (7, 1))
        total = len(mgr._owner(w)[2]) + len(mgr._owner("shared")[2])
        before = self.folders()
        res = mgr.run(
            "items_move_all",
            {
                "owner": w,
                "from_where": "inventory",
                "where": "shared:1",
                "to_owner": "shared",
            },
        )
        self.assertEqual(
            (res["moved"], res["placed"], res["left"]), (7, {"shared tab 1": 7}, [])
        )
        self.assertEqual(
            (
                len(mgr.stored_items(w, "inventory")),
                len(mgr.stored_items("shared", "shared:1")),
            ),
            (0, 7),
        )
        ch, st = (
            assert_clean(self, self.save / f"{w}.d2s"),
            assert_clean(self, self.stash_path),
        )
        self.assertEqual(len(ch.items.items) + len(st.items.items), total)
        new = [f for f in self.folders() if f not in before]
        self.assertEqual(len(new), 1)
        self.assertEqual(
            sorted(f.name for f in new[0].iterdir() if f.suffix in (".d2s", ".stash")),
            sorted([f"{w}.d2s", self.stash_path.name]),
        )
        mgr.run(
            "items_move_all",
            {
                "owner": "shared",
                "from_where": "shared:1",
                "where": "inventory",
                "to_owner": w,
            },
        )
        back = mgr.stored_items(w, "inventory")
        charms = [i for i in back if TABLES.is_type(i.code, "char")]
        self.assertEqual((len(back), len(charms)), (7, 3))
        # rows 4-7 first: a charm counts only there
        self.assertTrue(all(i.y >= 4 for i in charms), [(i.x, i.y) for i in charms])

    def test_a_grid_with_no_room_for_all_moves_nothing(self):
        files = {f.name: f.read_bytes() for f in self.save.iterdir()}
        folders = self.folders()
        with self.assertRaisesRegex(Refused, "room for .* nothing was moved"):
            self.mgr.run(
                "items_move_all",
                {"owner": "PaladinHammerdi", "from_where": "stash", "where": "cube"},
            )
        self.assertEqual({f.name: f.read_bytes() for f in self.save.iterdir()}, files)
        self.assertEqual(self.folders(), folders)

    def test_the_horadric_cube_does_not_go_inside_the_cube(self):
        w, mgr = "PaladinHammerdi", self.mgr
        res = mgr.run(
            "items_move_all", {"owner": w, "from_where": "inventory", "where": "cube"}
        )
        self.assertEqual((res["moved"], res["left"]), (6, [names.base("box")]))
        self.assertEqual(
            [i.code.strip() for i in mgr.stored_items(w, "inventory")], ["box"]
        )
        self.assertEqual(len(mgr.stored_items(w, "cube")), 6)
        key = next(
            d["key"]
            for d in mgr.run("items", {"owner": w})["items"]
            if d["code"] == "box"
        )
        with self.assertRaisesRegex(Refused, "does not go inside the cube"):
            mgr.run("item_copy", {"owner": w, "key": key, "where": "cube"})

    def test_delete_all_keeps_the_horadric_cube(self):
        w, mgr = "PaladinHammerdi", self.mgr
        res = mgr.run("items_remove_all", {"owner": w, "where": "inventory"})
        self.assertEqual((res["count"], res["kept"]), (6, [names.base("box")]))
        self.assertEqual(
            [i.code.strip() for i in mgr.stored_items(w, "inventory")], ["box"]
        )
        assert_clean(self, self.save / f"{w}.d2s")
        with self.assertRaisesRegex(Refused, "nothing to delete"):
            mgr.run("items_remove_all", {"owner": w, "where": "inventory"})

    # a character that loses its Horadric Cube gets back what was inside it; a character keeps one cube
    def cube_filled(self, w: str = "PaladinHammerdi") -> str:
        """w's six other inventory items put inside its cube; the cube's key (the inventory holds only it)."""
        self.mgr.run(
            "items_move_all", {"owner": w, "from_where": "inventory", "where": "cube"}
        )
        self.assertEqual(len(self.mgr.stored_items(w, "cube")), 6)
        return next(
            d["key"]
            for d in self.mgr.run("items", {"owner": w})["items"]
            if d["code"] == "box"
        )

    def assert_cube_emptied(self, w: str, res: dict, where: str = "inventory") -> None:
        self.assertEqual(len(res["cube_moved"]), 6)
        self.assertEqual({m["to"] for m in res["cube_moved"]}, {where})
        self.assertEqual(self.mgr.stored_items(w, "cube"), [])
        back = self.mgr.stored_items(w, where)
        charms = [i for i in back if TABLES.is_type(i.code, "char")]
        self.assertEqual((len(back), len(charms)), (6, 3))
        self.assertTrue(all(i.y >= 4 for i in charms), [(i.x, i.y) for i in charms])
        assert_clean(self, self.save / f"{w}.d2s")

    def test_deleting_the_horadric_cube_takes_out_what_was_inside(self):
        w = "PaladinHammerdi"
        res = self.mgr.run("item_remove", {"owner": w, "key": self.cube_filled()})
        self.assert_cube_emptied(w, res)

    def test_a_horadric_cube_moved_to_another_character_leaves_its_items_behind(self):
        w = "PaladinHammerdi"
        res = self.mgr.run(
            "item_move",
            {
                "owner": w,
                "key": self.cube_filled(),
                "where": "inventory",
                "to_owner": "eeeee",
            },
        )
        self.assert_cube_emptied(w, res)
        self.assertEqual(
            [i.code.strip() for i in self.mgr._owner("eeeee")[2]].count("box"), 1
        )
        assert_clean(self, self.save / "eeeee.d2s")

    def test_a_whole_inventory_moved_off_takes_the_items_out_of_its_cube(self):
        w = "PaladinHammerdi"
        self.cube_filled()
        res = self.mgr.run(
            "items_move_all",
            {
                "owner": w,
                "from_where": "inventory",
                "where": "shared:1",
                "to_owner": "shared",
            },
        )
        self.assertEqual((res["moved"], res["left"]), (1, []))
        self.assert_cube_emptied(w, res)

    def test_no_room_for_the_cubes_items_writes_nothing(self):
        w, mgr = "PaladinHammerdi", self.mgr
        key = self.cube_filled()
        mgr.run(
            "item_add",
            {"owner": w, "code": "isc", "where": "inventory, stash", "fill": True},
        )
        files = {f.name: f.read_bytes() for f in self.save.iterdir()}
        folders = self.folders()
        why = (
            "no room in the inventory, stash for 6 items from inside the Horadric Cube"
        )
        with self.assertRaisesRegex(Refused, why):
            mgr.run("item_remove", {"owner": w, "key": key})
        with self.assertRaisesRegex(Refused, why):
            mgr.run(
                "item_move",
                {"owner": w, "key": key, "where": "inventory", "to_owner": "eeeee"},
            )
        self.assertEqual({f.name: f.read_bytes() for f in self.save.iterdir()}, files)
        self.assertEqual(self.folders(), folders)

    def test_a_character_keeps_one_horadric_cube(self):
        w, other, mgr = "PaladinHammerdi", "Phasinghydravid", self.mgr
        key = next(
            d["key"]
            for d in mgr.run("items", {"owner": w})["items"]
            if d["code"] == "box"
        )
        files = {f.name: f.read_bytes() for f in self.save.iterdir()}
        with self.assertRaisesRegex(Refused, f"{w} already has a Horadric Cube"):
            mgr.run("item_copy", {"owner": w, "key": key, "where": "stash"})
        for op in ("item_copy", "item_move"):
            with self.assertRaisesRegex(
                Refused, f"{other} already has a Horadric Cube"
            ):
                mgr.run(
                    op,
                    {
                        "owner": w,
                        "key": key,
                        "where": "inventory, stash",
                        "to_owner": other,
                    },
                )
        self.assertEqual({f.name: f.read_bytes() for f in self.save.iterdir()}, files)
        # its own cube still moves between its inventory and stash
        mgr.run("item_move", {"owner": w, "key": key, "where": "stash"})
        self.assertEqual(
            [i.code.strip() for i in mgr.stored_items(w, "stash")].count("box"), 1
        )

    def test_move_all_to_a_character_with_a_cube_leaves_the_cube(self):
        w, other, mgr = "PaladinHammerdi", "Phasinghydravid", self.mgr
        a = {
            "owner": w,
            "from_where": "inventory",
            "where": "inventory, stash",
            "to_owner": other,
        }
        self.assertIn(
            "6 items (the Horadric Cube stays)", describe(mgr, "items_move_all", a)
        )
        res = mgr.run("items_move_all", a)
        self.assertEqual(
            (res["moved"], res["left"], res.get("cube_moved")),
            (6, [names.base("box")], None),
        )
        self.assertEqual(
            [i.code.strip() for i in mgr.stored_items(w, "inventory")], ["box"]
        )
        self.assertEqual([i.code.strip() for i in mgr._owner(other)[2]].count("box"), 1)
        why = f"nothing to move: only the Horadric Cube is there, and {other} already has one"
        with self.assertRaisesRegex(Refused, why):
            describe(mgr, "items_move_all", a)
        with self.assertRaisesRegex(Refused, why):
            mgr.run("items_move_all", a)


class KeptTrial(Sandbox):
    """The Character tab's tried copy is kept from one change to the next (rehearse.Trial): a change runs only
    itself, and the plan and the view are those of trying every change again on a fresh copy."""

    who = "PaladinHammerdi"

    def setUp(self):
        super().setUp()
        self.trial = rehearse.Trial()
        self.addCleanup(self.trial.close)
        v = charview.view(self.mgr, self.who, False)
        inv = [i["key"] for i in v["items"] if i["mode"] == 0 and i["where"].startswith("inventory (")]
        box = [i["key"] for i in v["items"] if i["mode"] == 0 and i["where"].startswith("stash (")]
        st = self.mgr.run("show", {"name": self.who, "section": "stats"})["stats"]
        w, self.moved = self.who, inv[0]
        self.steps = [
            {"op": "set_gold", "args": {"name": w, "gold": 1234}},
            {"op": "item_move", "args": {"owner": w, "key": inv[0], "where": "stash"}},
            {"op": "set_stats", "args": {"name": w, "vitality": st["vitality"] + 5}},
            {"op": "item_move", "args": {"owner": w, "key": box[0], "where": "inventory"}},
            {"op": "item_move", "args": {"owner": w, "key": inv[1], "where": "shared:1", "to_owner": "shared",
                                         "x": 0, "y": 0}},
            {"op": "set_gold", "args": {"name": w, "gold": 4321}},
            {"op": "item_move", "args": {"owner": w, "key": inv[0], "where": "inventory"}},
            {"op": "set_stats", "args": {"name": w, "energy": st["energy"] + 3}},
        ]

    def tried(self, steps, keep):
        return rehearse.rehearse_steps(self.mgr, charview.check(steps), charview.describe,
                                       lambda sb: charview.view(sb, self.who, False), keep=keep)

    @staticmethod
    def answer(pl):
        return [s.line for s in pl.steps], pl.details, pl.stamp, pl.failed, pl.view

    def backups(self) -> int:
        return len(list(self.trial.sb.backup_dir.iterdir()))

    def test_a_growing_list_gives_the_answer_of_a_fresh_try(self):
        for n in range(1, len(self.steps) + 1):
            pl = self.tried(self.steps[:n], self.trial)
        self.assertIsNone(pl.failed)
        self.assertEqual(self.answer(pl), self.answer(self.tried(self.steps, None)))

    def test_only_the_new_step_runs(self):
        sb, count = None, 0
        for n in range(1, len(self.steps) + 1):
            pl = self.tried(self.steps[:n], self.trial)
            if sb is None:
                sb = self.trial.sb
            self.assertIs(self.trial.sb, sb)
            added = sum(1 for s in pl.steps if s.page == n - 1)   # the step and any stat-point step before it
            self.assertEqual(self.backups(), count + added)
            count += added

    def test_the_same_list_again_runs_nothing(self):
        for n in range(1, 4):
            first = self.tried(self.steps[:n], self.trial)
        count = self.backups()
        again = self.tried(self.steps[:3], self.trial)
        self.assertEqual(self.backups(), count)
        self.assertEqual(([s.line for s in again.steps], again.view), ([s.line for s in first.steps], first.view))

    def test_a_step_back_starts_a_fresh_copy(self):
        for n in range(1, 5):
            self.tried(self.steps[:n], self.trial)
        sb = self.trial.sb
        pl = self.tried(self.steps[:2], self.trial)
        self.assertIsNot(self.trial.sb, sb)
        self.assertEqual(self.answer(pl), self.answer(self.tried(self.steps[:2], None)))

    def test_a_changed_real_file_starts_a_fresh_copy(self):
        self.tried(self.steps[1:3], self.trial)
        sb = self.trial.sb
        self.mgr.run("set_gold", {"name": self.who, "gold": 777})
        pl = self.tried(self.steps[1:3] + self.steps[:1], self.trial)
        self.assertIsNot(self.trial.sb, sb)
        now = rehearse.stamp(self.save)
        self.assertEqual(pl.stamp, {f: now[f] for f in pl.stamp})
        mine = next(d for d in pl.details if d["who"] == self.who)
        self.assertIn(["Gold", "777", "1234"], mine["rows"])
        self.assertEqual(self.answer(pl), self.answer(self.tried(self.steps[1:3] + self.steps[:1], None)))

    def test_a_refused_step_closes_the_trial(self):
        self.tried(self.steps[:2], self.trial)
        folder = Path(self.trial.dir.name)
        bad = {"op": "item_remove", "args": {"owner": self.who, "key": "000000000000"}}
        pl = self.tried(self.steps[:2] + [bad], self.trial)
        self.assertEqual(pl.failed, 2)
        self.assertEqual((self.trial.sb, self.trial.done, folder.exists()), (None, [], False))
        pl = self.tried(self.steps[:3], self.trial)
        self.assertEqual(self.answer(pl), self.answer(self.tried(self.steps[:3], None)))

    def test_a_peek_reads_the_kept_copy_only_when_it_is_those_steps(self):
        steps = charview.check(self.steps[:3])
        self.tried(self.steps[:3], self.trial)
        sb, done, count = self.trial.sb, list(self.trial.done), self.backups()

        def read(copy):
            return charview.item_options(copy, self.who, self.moved, False)
        with mock.patch.object(rehearse, "_copy", wraps=rehearse._copy) as copied:
            got = rehearse.peek(self.mgr, steps, read, keep=self.trial)
        copied.assert_not_called()
        self.assertEqual(got, rehearse.peek(self.mgr, steps, read))
        rehearse.peek(self.mgr, steps[:2], read, keep=self.trial)
        self.assertEqual((self.trial.sb, self.trial.done, self.backups()), (sb, done, count))

    def test_a_whole_grid_is_one_checked_step(self):
        w = self.who
        move = {
            "op": "items_move_all",
            "args": {
                "owner": w,
                "from_where": "inventory",
                "where": "shared:1",
                "to_owner": "shared",
            },
        }
        wipe = {"op": "items_remove_all", "args": {"owner": w, "where": "inventory"}}
        self.assertEqual(
            charview.check([move, wipe]), [(s["op"], s["args"]) for s in (move, wipe)]
        )
        for op, k, bad in (
            ("items_move_all", "from_where", "belt"),
            ("items_move_all", "where", "stash,cube"),
            ("items_remove_all", "where", "stash,cube"),
        ):
            step = move if op == "items_move_all" else wipe
            self.assertEqual(
                charview.check([{"op": op, "args": {**step["args"], k: bad}}]),
                f"{op}: where?",
            )
        belt_wipe = {"op": "items_remove_all", "args": {"owner": w, "where": "belt"}}
        self.assertEqual(
            charview.check([belt_wipe]), [(belt_wipe["op"], belt_wipe["args"])]
        )
        self.assertEqual(
            describe(self.mgr, move["op"], move["args"]),
            f"Move all 7 items: inventory of {w} -> shared stash tab 1",
        )
        self.assertEqual(
            describe(self.mgr, wipe["op"], wipe["args"]),
            f"Delete all 6 items in {w}'s inventory (the Horadric Cube and quest items stay)",
        )
        pl = self.tried([move], None)
        self.assertEqual((len(pl.steps), pl.failed), (1, None))

    def test_close_removes_the_folder(self):
        self.tried(self.steps[:1], self.trial)
        folder = Path(self.trial.dir.name)
        self.assertTrue(folder.is_dir())
        self.trial.close()
        self.trial.close()
        self.assertFalse(folder.exists())

    def test_a_throwaway_manager_is_not_flushed(self):
        with mock.patch("pd2save.ops.os.fsync", side_effect=OSError(errno.EIO, "no flush here")) as fsync:
            quick = SaveManager(self.save, None, self.tmp / "quick", tables=TABLES, game_running=lambda: False,
                                durable=False)
            quick.run("set_gold", {"name": self.who, "gold": 4321})
            self.assertEqual((self.char(self.who).get_stat("gold"), len(list(quick.backup_dir.iterdir()))), (4321, 1))
            with self.assertRaises(OSError):
                self.mgr.run("set_gold", {"name": self.who, "gold": 1234})
            self.assertTrue(fsync.called)

    def test_socketed_items_are_checked_without_naming_them(self):
        for f in SAVES:
            self.assertEqual(gamecheck.character_problems(Character.parse(f.read_bytes(), TABLES), TABLES), [], f.name)
        self.assertEqual(gamecheck.stash_problems(SharedStash.parse(STASH.read_bytes(), TABLES), TABLES), [])
        ch = Character.parse((self.save / f"{self.who}.d2s").read_bytes(), TABLES)
        self.assertTrue(any(getattr(it, "children", None) for it in ch.items.items))
        with mock.patch.object(gamecheck, "_name", wraps=gamecheck._name) as named:
            self.assertEqual(gamecheck.character_problems(ch, TABLES), [])
        named.assert_not_called()
        top = next(it for it in ch.items.items if it.mode == 0)
        top.set_position(MODE_SOCKET, top.location, top.x, top.y, top.page)
        self.assertTrue(any(p.endswith("is in socket mode but not inside an item")
                            for p in gamecheck.character_problems(ch, TABLES)))


class SaveFolderAccess(LocalPage):
    """Read-only save files and protected Save folders: rehearsal still works, protected folders warn up front,
    and failed applies stay retryable."""

    def test_readonly_save_rehearses_and_stays_retryable(self):
        target = self.save / f"{self.name}.d2s"
        other = next(p for p in sorted(self.save.glob("*.d2s")) if p != target)
        before = target.read_bytes()
        target.chmod(0o444)
        other.chmod(0o444)
        try:
            # Chat rehearsal works cleanly on a read-only save
            pl = rehearse.rehearse(self.app.rv, [{"do": "gold", "gold": 4321}], self.name)
            self.assertEqual(len(pl.steps), 1)
            self.assertEqual(pl.asks, [])

            # Character tab rehearsal works cleanly, including _with_points rollback when stat points fall short
            heavy_steps = [
                ("set_level", {"name": self.name, "level": 70}),
                ("set_stats", {"name": self.name, "strength": 1, "statpts": 0}),
                ("item_add", {"owner": self.name, "code": "uar", "where": "stash"}),
            ]
            pl_pre = rehearse.rehearse_steps(self.mgr, heavy_steps, describe)
            self.assertIsNone(pl_pre.failed)
            key = rehearse.peek(
                self.mgr,
                heavy_steps,
                lambda sb: next(
                    i["key"]
                    for i in sb.run("items", {"owner": self.name})["items"]
                    if i.get("where", "").startswith("stash") and i.get("code") == "uar"
                ),
            )
            pl_fail = rehearse.rehearse_steps(
                self.mgr,
                [*heavy_steps, ("equip_item", {"name": self.name, "owner": self.name, "key": key, "slot": "torso"})],
                describe,
            )
            self.assertEqual(pl_fail.failed, 3)
            self.assertTrue(pl_fail.asks)
            self.assertIn("strength", pl_fail.asks[0].question.lower())

            # Plan via app.plan -> app.apply refuses with no orphan backup, keeps plan retryable, names only target
            planned = self.app.plan(None, self.name, [{"do": "gold", "gold": 4321}])
            pid = planned["id"]
            self.assertIsNotNone(pid)
            backups_before = sorted(self.mgr.backup_dir.iterdir()) if self.mgr.backup_dir.exists() else []
            res = self.app.apply(pid)
            self.assertEqual(res["done"], [])
            self.assertTrue(res.get("retry"))
            self.assertIn(pid, self.app.plans)
            self.assertIn(target.name, res["error"])
            self.assertNotIn(other.name, res["error"])
            self.assertIn("read-only", res["error"])
            backups_after = sorted(self.mgr.backup_dir.iterdir()) if self.mgr.backup_dir.exists() else []
            self.assertEqual(backups_after, backups_before)
            self.assertEqual(target.read_bytes(), before)

            # After restoring write permission, retrying the exact same plan id succeeds
            target.chmod(0o644)
            res2 = self.app.apply(pid)
            self.assertEqual(len(res2["done"]), 1)
            self.assertNotIn("error", res2)
            self.assertEqual(self.char().get_stat("gold"), 4321)
        finally:
            for p in (target, other):
                if p.exists():
                    p.chmod(0o644)

    def test_program_files_and_error_classification(self):
        from localedit import winsys

        self.assertTrue(winsys.under_program_files(r"C:\Program Files (x86)\Diablo II\Save"))
        self.assertTrue(winsys.under_program_files(r"D:\Program Files\Diablo II\Save"))
        self.assertFalse(winsys.under_program_files(r"C:\Games\Diablo II\Save"))

        pf_path = Path(r"C:\Program Files (x86)\Diablo II\Save")
        win5 = PermissionError(errno.EACCES, "Access is denied")
        win5.winerror = 5
        for err in (PermissionError(errno.EACCES, "denied"), PermissionError(errno.EPERM, "not permitted"), win5):
            with (
                mock.patch.object(self.app.mgr, "save_dir", pf_path),
                mock.patch.object(winsys, "can_write", return_value=err),
            ):
                msg = self.app._check_save()
            self.assertIn("Run as administrator", msg)
            self.assertIn("outside Program Files", msg)

        enospc = OSError(errno.ENOSPC, "No space left on device")
        win32 = PermissionError(errno.EACCES, "sharing violation")
        win32.winerror = 32
        for err in (enospc, win32):
            with (
                mock.patch.object(self.app.mgr, "save_dir", pf_path),
                mock.patch.object(winsys, "can_write", return_value=err),
            ):
                self.assertEqual(self.app._check_save(), "")
                self.assertEqual(self.app.save_problem, "")

    def test_save_check_endpoint_updates_and_clears_state(self):
        from localedit import winsys

        denied = PermissionError(errno.EACCES, "Access is denied")
        with mock.patch.object(winsys, "can_write", return_value=denied):
            st, body = self.req("/api/save_check", {})
            self.assertEqual(st, 200)
            out = json.loads(body)
            self.assertFalse(out["ok"])
            self.assertIn("access was denied", out["save_problem"])
            state = json.loads(self.req("/api/state")[1])
            self.assertEqual(state["save_problem"], out["save_problem"])

        st, body = self.req("/api/save_check", {})
        self.assertEqual(st, 200)
        out = json.loads(body)
        self.assertTrue(out["ok"])
        self.assertEqual(out["save_problem"], "")
        state = json.loads(self.req("/api/state")[1])
        self.assertEqual(state["save_problem"], "")


class SaveFolders(unittest.TestCase):
    """An install with two Save folders (`<game>\\Save` and its VirtualStore copy): the one the game wrote last
    opens, the page switches between them, and each keeps its own backups and changes.json."""

    who = "PaladinHammerdi"

    def setUp(self):
        import shutil
        import tempfile
        from localedit import winsys
        self.winsys = winsys
        self.tmp = Path(tempfile.mkdtemp(suffix="_bisburg"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.game = self.pd2("Diablo II")
        self.gs = self.game / "Save"
        self.vs = self.tmp / "local" / "VirtualStore" / str(self.game).lstrip("\\/") / "Save"
        self.data = self.tmp / "data"
        for p in (mock.patch.object(winsys, "WINDOWS", True),
                  mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "local")}),
                  mock.patch.object(winsys, "game_running", return_value=False),
                  mock.patch("pd2save.tables.load_tables", return_value=TABLES)):
            p.start()
            self.addCleanup(p.stop)

    def pd2(self, name: str) -> Path:
        game = self.tmp / name
        (game / "ProjectD2").mkdir(parents=True)
        (game / "ProjectD2" / "ProjectDiablo.dll").write_bytes(b"")
        return game

    def fill(self, folder: Path, t: int | None = None) -> Path:
        import shutil
        folder.mkdir(parents=True, exist_ok=True)
        for f in [p for p in SAVES if p.stem == self.who] + [STASH]:
            shutil.copy(f, folder / f.name)
        if t is not None:
            os.utime(folder / f"{self.who}.d2s", ns=(t, t))
        return folder

    def open(self, ready=True, **kw):
        from localedit import app as appmod
        a = appmod.App(port=0, data_dir=str(self.data), tables_dir="fixture", model_url="http://127.0.0.1:9", **kw)
        self.addCleanup(a.trial.close)
        if ready:
            self.ready(a)
        return a

    def ready(self, a):
        import time
        a._load_tables()
        end = time.time() + 5
        while a.tables_state != "ready" and time.time() < end:   # the switch's own reader thread
            time.sleep(0.01)
        self.assertEqual(a.tables_state, "ready", a.problem)

    def write(self, a, *steps):
        out = a.change(self.who, list(steps))
        self.assertIn("id", out, out)
        self.assertTrue(a.apply(out["id"])["done"])

    def cfg(self) -> dict:
        return json.loads((self.data / "config.json").read_text())

    def test_the_folder_the_game_wrote_last_opens(self):
        pick = self.winsys.save_dir_for
        self.assertEqual(pick(self.game), self.gs)                 # neither folder there
        self.gs.mkdir()
        self.vs.mkdir(parents=True)
        self.assertEqual(pick(self.game), self.gs)                 # neither holds a character
        self.fill(self.vs, 2_000_000_000_000_000_000)
        self.assertEqual(pick(self.game), self.vs)                 # only VirtualStore does
        self.fill(self.gs, 1_000_000_000_000_000_000)
        self.assertEqual(pick(self.game), self.vs)                 # VirtualStore written last
        self.assertEqual(self.winsys.legacy_save_dir_for(self.game), self.vs)
        self.fill(self.gs, 3_000_000_000_000_000_000)
        self.assertEqual(pick(self.game), self.gs)                 # <game>\Save written last
        self.assertEqual(self.winsys.save_candidates(self.game), [self.gs, self.vs])
        self.fill(self.vs, 3_000_000_000_000_000_000)
        self.assertEqual(pick(self.game), self.gs)                 # a tie: <game>\Save
        (self.vs / f"{self.who}.d2s").unlink()
        self.assertEqual(pick(self.game), self.gs)                 # only <game>\Save holds one
        with mock.patch.object(self.winsys, "WINDOWS", False):
            self.assertEqual(self.winsys.save_dirs_of(self.game), [self.gs])

    def test_switching_folders(self):
        self.fill(self.gs, 1_000_000_000_000_000_000)
        self.fill(self.vs, 2_000_000_000_000_000_000)
        a = self.open(game_dir=str(self.game))
        st = a.state()
        self.assertEqual((a.save, st["save_pinned"], st["save_other"]), (self.vs, False, str(self.gs)))
        old = a.mgr.backup_dir
        a.last, a.plans, a.selected = {"lines": ["x"]}, {"p": {}}, self.who
        for bad in (str(self.tmp), str(self.game), "", None):       # not a Save folder of this install
            self.assertIn("error", a.use_save_dir(bad))
            self.assertEqual((a.save, a.selected, a.mgr.backup_dir), (self.vs, self.who, old))
        self.assertEqual(a.use_save_dir(str(self.gs)), {"ok": True, "saved": True})
        self.assertEqual((a.save, a.last, a.plans, a.selected), (self.gs, None, {}, None))
        self.assertNotEqual(a.mgr.backup_dir, old)
        self.ready(a)
        st = a.state()
        self.assertEqual((st["save_dir"], st["save_pinned"], st["save_other"]), (str(self.gs), True, str(self.vs)))
        self.assertEqual(self.cfg()["save_dir"], str(self.gs))
        self.assertEqual(a.use_save_dir(str(self.gs) + os.sep), {"ok": True})   # the one open now: nothing to do

    def test_each_folder_keeps_its_own_backups_and_written_hashes(self):
        self.fill(self.gs, 2_000_000_000_000_000_000)
        self.fill(self.vs, 1_000_000_000_000_000_000)
        a = self.open(game_dir=str(self.game))
        self.assertEqual(a.save, self.gs)
        self.write(a, {"op": "set_gold", "args": {"name": self.who, "gold": 1234}},
                   {"op": "stash_counters", "args": {"counts": {"r01": 5}}})
        labels = [b["label"] for b in a.backups(self.who, stash=True)["backups"]]
        self.assertTrue(labels and a.state()["can_undo"])
        a.use_save_dir(str(self.vs))
        self.ready(a)
        st = a.state()
        self.assertEqual((st["gone"], st["can_undo"]), ([], False))
        self.assertFalse(a.mgr.backup_dir.exists() and any(a.mgr.backup_dir.iterdir()))
        for stash in (False, True):
            r = a.backups(self.who, stash=stash)
            self.assertEqual((r["backups"], r["played"]), ([], False))
        self.write(a, {"op": "stash_counters", "args": {"counts": {"r02": 7}}})
        a.use_save_dir(str(self.gs))
        self.ready(a)
        r = a.backups(self.who, stash=True)
        self.assertEqual(([b["label"] for b in r["backups"]], r["played"]), (labels, False))
        self.assertFalse(a.backups(self.who)["played"])
        self.assertTrue(all(p.is_dir() for p in a.mgr.backup_dir.iterdir()))
        self.assertEqual(sorted(p.name for p in self.data.glob("changes*.json")),
                         sorted(["changes.json", f"changes-{a._backups_for(self.vs).name[8:]}.json"]))

    def test_legacy_backups_a_gone_pin_and_another_install(self):
        from localedit.app import _save_key
        self.fill(self.gs, 2_000_000_000_000_000_000)
        self.fill(self.vs, 1_000_000_000_000_000_000)
        (self.data / "backups" / "20260101-000000-old").mkdir(parents=True)   # made by a build before this one
        (self.data / "config.json").write_text(json.dumps({"save_dir": str(self.tmp / "gone" / "Save")}))
        a = self.open(game_dir=str(self.game))
        self.assertEqual((a.save, a.save_pinned, a.state()["save_pinned"]), (self.gs, False, False))
        self.assertNotIn("save_dir", self.cfg())
        self.assertEqual(self.cfg()["backups_home"], _save_key(self.winsys.legacy_save_dir_for(self.game)))
        self.assertTrue(a.mgr.backup_dir.name.startswith("backups-"))
        a.use_save_dir(str(self.vs))
        self.assertEqual(a.mgr.backup_dir, self.data / "backups")   # the old backups stay with VirtualStore
        self.ready(a)
        other = self.pd2("Other PD2")
        self.fill(other / "Save")
        self.assertEqual(a.use_game_dir(str(other)), {"ok": True, "saved": True})
        self.assertEqual((a.game, a.save, a.save_pinned, a.selected), (other, other / "Save", False, None))
        self.assertNotIn("save_dir", self.cfg())
        self.assertEqual(self.cfg()["game_dir"], str(other))
        self.ready(a)
        mgr, bare = a.mgr, self.pd2("Bare PD2")                        # PD2 never started: no Save folder
        self.assertIn("no Save folder yet", a.use_game_dir(str(bare))["error"])
        self.assertEqual((a.mgr, a.game, a.problem), (mgr, other, ""))  # the open folder stays open
        b = self.open(ready=False, game_dir=str(self.tmp / "not PD2"))
        self.assertEqual((b.problem_kind, b.mgr), ("no_game", None))
        self.assertIn("error", b.use_game_dir(str(bare)))
        self.assertEqual((b.problem_kind, b.game), ("no_save", bare))
