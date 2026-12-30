"""The affixes that give sockets (Mechanic's, Artisan's, Jeweler's) say so in the builder's list, and chat makes a
magic or rare item with the socket count asked for ("a magic monarch with 4 sockets and 30 fbr")."""

from __future__ import annotations

import unittest

from localedit import affixes, charview
from localedit.resolve import Ask, Resolver
from pd2save import forge

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, TABLES, Sandbox
except unittest.SkipTest as e:
    BASE_STRINGS, TABLES, Sandbox = False, None, unittest.TestCase
    NO_DATA = str(e)
else:
    NO_DATA = ""

MONARCH, ARCHON, PHASE, SHAKO = "uit", "utp", "7cr", "uap"
NAMES = "needs a whole table set (string.tbl)"


def socket_line(a: dict) -> list:
    return [ln for ln in a["lines"] if ln.startswith("Sockets (")]


class Socketed(Sandbox):
    def rows(self, code: str, quality: str = "magic", ilvl=None) -> dict:
        """{(suffix, id): row} of the builder's affixes that have a socket property."""
        if TABLES.item(code) is None:
            self.skipTest(f"no {code} in these tables")
        o = charview.build_options(self.mgr, quality, code, None, ilvl)
        out = {}
        for side in ("prefixes", "suffixes"):
            for a in o[side]:
                row = TABLES.magic_affix(side == "suffixes", a["id"])
                mods = [row.get(f"mod{k}code", "").strip() for k in (1, 2, 3)]
                if "sock" in mods:
                    out[side == "suffixes", a["id"]] = a
        if not out:
            self.skipTest("no socket affix in these tables")
        return out


@unittest.skipIf(NO_DATA, NO_DATA)
class BuilderLines(Socketed):
    def test_every_socket_affix_has_its_line(self):
        for code in (MONARCH, ARCHON, PHASE, SHAKO):
            for lv in (None, 40, 25):
                with self.subTest(code, ilvl=lv):
                    for (sfx, i), a in self.rows(code, ilvl=lv).items():
                        at = lv or forge.MAX_LEVEL
                        most = forge.affix_sockets(TABLES, sfx, i, code, at)[-1]
                        self.assertEqual(a["lines"][0], f"Sockets ({most})")
                        self.assertLessEqual(most, forge.max_sockets(TABLES, code, at))

    def test_the_base_caps_the_count(self):
        three = [
            a
            for (sfx, i), a in self.rows(SHAKO).items()
            if TABLES.magic_affix(sfx, i).get("mod1param", "").strip() == "3"
        ]
        self.assertTrue(three)
        for a in three:
            self.assertEqual(a["lines"], ["Sockets (2)"])

    def test_search(self):
        want = {i for _, i in self.rows(MONARCH)}
        got = self.mgr.run(
            "forge_options",
            {"kind": "affix", "base": MONARCH, "query": "socket", "limit": 500},
        )["results"]
        self.assertEqual({a["id"] for a in got}, want)


class Words(unittest.TestCase):
    def test_words_for_sockets(self):
        for said in ("4 sockets", "4 os", "4os", "4 soc", "4 socs", "4 socketed"):
            with self.subTest(said):
                w = affixes.read(said, None)
                self.assertEqual((w.words, w.number), ({"socket"}, 4))


@unittest.skipIf(NO_DATA or not BASE_STRINGS, NO_DATA or NAMES)
class Chat(Socketed):
    def setUp(self) -> None:
        super().setUp()
        self.rv = Resolver(self.mgr)

    def ask(self, cmd) -> Ask:
        got = self.rv._c_forge(cmd, self.name)
        self.assertIsInstance(got, Ask)
        return got

    def make(self, cmd, sockets: int):
        """The step of `cmd`, whose built item has `sockets` and whose line says so."""
        got = self.rv._c_forge(cmd, self.name)
        self.assertNotIsInstance(got, Ask, getattr(got, "question", ""))
        pv = self.mgr.run("forge_preview", {"spec": got.args["spec"]})
        self.assertEqual(pv["item"]["sockets"], sockets, got.line)
        self.assertIn(f"Sockets ({sockets})", got.line)
        return got

    def cmd(self, base: str, *wishes: str, quality: str = "magic") -> dict:
        return {
            "do": "forge",
            "quality": quality,
            "base": base,
            "affixes": list(wishes),
        }

    def test_count_and_another_affix(self):
        for base, wishes, n, name in (
            ("monarch", ("4 sockets", "30 fbr"), 4, "Jeweler's Monarch of Deflecting"),
            ("monarch", ("30 fbr", "4 sockets"), 4, "Jeweler's Monarch of Deflecting"),
            (
                "archon plate",
                ("4 sockets", "100 life"),
                4,
                "Jeweler's Archon Plate of the Whale",
            ),
            (
                "archon plate",
                ("4 os", "100 life"),
                4,
                "Jeweler's Archon Plate of the Whale",
            ),
            ("crystal sword", ("3 sockets",), 3, "Artisan's Crystal Sword"),
        ):
            with self.subTest(base, wishes=wishes):
                self.assertIn(name, self.make(self.cmd(base, *wishes), n).line)

    def test_whole_request(self):
        cmd = affixes.spot("make me a magic monarch with 4os and 30 fbr")
        self.make(cmd, 4)

    def test_every_count_on_a_monarch(self):
        for n in (1, 2, 3, 4):
            with self.subTest(n):
                self.make(self.cmd("monarch", f"{n} sockets", "30 fbr"), n)

    def test_one_socket(self):
        step = self.make(self.cmd("monarch", "1 socket", "30 fbr"), 1)
        self.assertEqual(step.args["spec"]["rolls"], {"p0:1": 1})
        self.assertNotIn("Sockets (2)", step.line)

    def test_one_socket_as_first_and_second_prefix(self):
        wishes = ["100 ed", "30 fbr", "20 fhr", "20 fire resist"]
        for at, key in ((0, "p0:1"), (1, "p1:1")):
            with self.subTest(key):
                said = wishes[:at] + ["1 socket"] + wishes[at:]
                step = self.make(self.cmd("monarch", *said, quality="rare"), 1)
                self.assertEqual(step.args["spec"]["rolls"], {key: 1})

    def test_no_number_is_the_most(self):
        self.make(self.cmd("monarch", "sockets", "30 fbr"), 4)

    def test_more_than_an_affix_gives(self):
        for base, wishes, most in (
            ("shako", ("3 sockets", "30 life"), 2),
            ("phase blade", ("5 sockets", "40 ias"), 4),
        ):
            with self.subTest(base):
                ask = self.ask(self.cmd(base, *wishes))
                self.assertIn(f"The most a magic {base.title()} can roll", ask.question)
                self.assertIn(f"Sockets ({most})", ask.question)
                self.make(ask.picks[0]["commands"][0], most)

    def test_a_count_no_affix_gives(self):
        ask = self.ask(self.cmd("monarch", "0 sockets", "30 fbr"))
        self.assertEqual(len(ask.picks), 4)
        for n, o in enumerate(ask.picks, 1):
            self.make(o["commands"][0], n)

    def test_two_counts(self):
        ask = self.ask(self.cmd("monarch", "1 socket", "2 sockets", "30 fbr"))
        self.assertEqual(ask.question, "1 or 2 sockets?")
        for n, o in enumerate(ask.picks, 1):
            self.make(o["commands"][0], n)

    def test_asks_as_before(self):
        ask = self.ask(self.cmd("monarch", "4 sockets"))
        self.assertIn("Name 1 more", ask.question)
        ask = self.ask(self.cmd("ring", "2 sockets", "20 str"))
        self.assertIn(
            'No affix that rolls on a magic Ring gives "2 sockets"', ask.question
        )

    def test_item_level_that_caps_the_base(self):
        """An affix that only rolls at a low item level: the count is what the base can have there."""
        real = self.rv._forge_affix_windows
        socks = set(self.rows(PHASE))

        def low(code, qid, top):
            """As if everything but the socket affixes stopped at item level 25, where a Phase Blade has 3."""
            out = {}
            for k, (a, b) in real(code, qid, top).items():
                if k in socks or a <= 25:
                    out[k] = (a, b if k in socks else min(b, 25))
            return out

        self.rv._forge_affix_windows = low
        cap = forge.max_sockets(TABLES, PHASE, 25)
        self.assertEqual(cap, 3)
        got = self.rv._c_forge(
            self.cmd("phase blade", "4 sockets", "10 ias"), self.name
        )
        self.assertIsInstance(got, Ask)
        step = self.make(self.cmd("phase blade", "sockets", "10 ias"), 3)
        self.assertLessEqual(step.args["spec"]["ilvl"], 25)

    def test_without_sockets(self):
        got = self.rv._c_forge(self.cmd("jewel", "15 ias", "40 ed"), self.name)
        self.assertNotIsInstance(got, Ask)
        self.assertNotIn("rolls", got.args["spec"])
        self.assertNotIn("Sockets", got.line)


if __name__ == "__main__":
    unittest.main()
