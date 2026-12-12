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
from localedit import charview
from localedit.charview import describe
from localedit.resolve import Resolver, merc_can_use
from pd2save.d2s import OFF_STATUS, Character
from pd2save.ops import PartlyWritten, Refused

from . import support as names
from .support import STASH, TABLES, Sandbox, assert_clean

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

    def test_items_with_chosen_stats_are_asked(self):
        out = g("make me an amulet with +3 to all skills", [{"do": "give", "item": "amulet"}])
        self.assertEqual(out[0]["do"], "ask")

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


class MercBases(unittest.TestCase):
    def test_act2_mercenary_takes_polearms_not_hammers(self):
        self.assertTrue(merc_can_use(TABLES, 2, "7wc"))    # Giant Thresher (polearm)
        self.assertFalse(merc_can_use(TABLES, 2, "7m7"))   # Thunder Maul (hammer)
        self.assertTrue(merc_can_use(TABLES, 2, "uap"))    # a helm: every mercenary wears one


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
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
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


REAL_REPLACE = os.replace   # captured before any test patches it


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
