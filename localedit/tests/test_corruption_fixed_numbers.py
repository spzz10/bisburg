"""A corruption asked for with a number it cannot have ("corrupt my windforce with 2 sockets") is asked back, not
made with another number."""

from __future__ import annotations

import unittest

from localedit import engine
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "Ninety"
SHAKO = "harlequin crest"
SOJ = "stone of jordan"
# a weapon's outcome with a rolled line and a fixed one
MIXED = "ed and {} deadly strike"


@unittest.skipIf(NO_DATA, NO_DATA)
class CorruptionFixedNumbers(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.rv = Resolver(self.mgr)
        self.made: set[str] = set()

    def names(self, said: str) -> None:
        """Skips words that only the game's own strings know: the trimmed tables show raw stat keys."""
        if not BASE_STRINGS and any(w in said for w in ("fcr", "cast", "skills")):
            self.skipTest(f"no names for {said} in these tables")

    def read(self, request: str, cmd: dict):
        chars = self.rv.characters()
        return engine._read(self.rv, request, WHO, True, chars, [cmd], {}).result

    def spec(self, item: str) -> dict:
        got = self.rv.cat.find(item, ("unique", "set"))
        if not got.ok:
            self.skipTest(f"no {item} in these tables")
        res = self.read(f"give me a {item}", {"do": "give", "item": item})
        return res.steps[0].args["spec"]

    def corrupt(self, item: str, outcome: str | None, request: str | None = None):
        if item not in self.made:
            spec = self.spec(item)
            args = {"owner": WHO, "spec": spec, "where": "inventory"}
            self.mgr.run("forge_item", args)
            self.made.add(item)
        cmd = {"do": "corrupt", "item": item}
        if outcome is not None:
            cmd["outcome"] = outcome
        return self.read(request or f"corrupt my {item} with {outcome}", cmd)

    def new(self, do: str, item: str, outcome: str, **more):
        self.spec(item)
        cmd = {"do": do, "item": item, "corrupt": outcome, **more}
        request = f"{do} me a {item} corrupted with {outcome}"
        if "sockets" in more:
            request += f" and {more['sockets']} sockets"
        return self.read(request, cmd)

    def refused(self, res, *words: str):
        self.assertEqual([s.line for s in res.steps], [])
        self.assertEqual(len(res.asks), 1)
        for w in words:
            self.assertIn(w, res.asks[0].question)
        return res.asks[0]

    def planned(self, res, *lines: str, op: str = "item_edit"):
        self.assertEqual([a.question for a in res.asks], [])
        # an equip may raise the character's strength first
        ops = [s.op for s in res.steps if s.op != "set_stats"]
        self.assertEqual(ops, [op])
        for line in lines:
            self.assertIn(line, res.steps[-1].line)
        return res.steps[-1]

    def test_refused(self):
        for item, said, words in (
            ("windforce", "1 socket", ("Sockets on", "3, 4, 5 or 6, not 1.")),
            ("windforce", "2 sockets", ("Sockets on", "3, 4, 5 or 6, not 2.")),
            (SHAKO, "3 sockets", ("1 or 2, not 3.",)),
            (SHAKO, "3os", ("1 or 2, not 3.",)),
            ("stormshield", "4 sockets", ("Sockets on", "not 4.")),
            (SHAKO, "+3 skills", ("All Skills on", "can only be 1, not 3.")),
            (SOJ, "40 fcr", ("Faster Cast Rate on", "not 40.")),
            (SOJ, "40 cast", ("Faster Cast Rate on", "not 40.")),
        ):
            with self.subTest(item=item, said=said):
                self.names(said)
                self.refused(self.corrupt(item, said), *words)

    def test_each_button_plans_its_value(self):
        for item, said, n in (
            ("windforce", "2 sockets", 4),
            (SHAKO, "3 sockets", 2),
            (SHAKO, "+3 skills", 1),
            (SOJ, "40 fcr", 1),
            ("windforce", MIXED.format(40), 2),
        ):
            with self.subTest(item=item, said=said):
                self.names(said)
                choices = self.refused(self.corrupt(item, said)).choices
                self.assertEqual(len(choices), n)
                start = f"corrupt my {item} with "
                for choice in choices:
                    self.assertTrue(choice.startswith(start), choice)
                    line = choice[len(start) :]
                    self.planned(self.corrupt(item, line, choice), line)

    def test_new_item_refused(self):
        for do in ("give", "equip"):
            for item, said in (("windforce", "2 sockets"), (SHAKO, "+3 skills")):
                with self.subTest(do=do, item=item):
                    self.names(said)
                    ask = self.refused(self.new(do, item, said), "corruption can")
                    self.assertEqual(ask.choices, [])

    def test_fixed_line_beside_a_rolled_one(self):
        self.refused(
            self.corrupt("windforce", MIXED.format(40)),
            "Deadly Strike on",
            "can be 20 to 30, not 40.",
        )
        step = self.planned(
            self.corrupt("windforce", "60 ed and 25 deadly strike"),
            "+60% Enhanced Damage",
            "+25% Chance of Deadly Strike",
        )
        self.assertEqual(list(step.args["changes"]["rolls"].values()), [60])

    def test_a_number_only_another_corruption_has(self):
        self.refused(
            self.corrupt("windforce", MIXED.format(28)),
            "with +70% Enhanced Damage can only be 25, not 28.",
        )
        self.names("fcr")
        self.refused(
            self.corrupt("windforce", "20 fcr and 5 cold skill damage"),
            "with +5% to Cold Skill Damage can only be 10, not 20.",
        )

    def test_no_number(self):
        for item, said, line in (
            ("windforce", "sockets", "Sockets (6)"),
            (SHAKO, "+skills", "+1 to All Skills"),
            (SOJ, "fcr", "+10% Faster Cast Rate"),
        ):
            with self.subTest(item=item, said=said):
                self.names(said)
                self.planned(self.corrupt(item, said), line)

    def test_a_number_it_has(self):
        for item, said, line in (
            *(("windforce", f"{n} sockets", f"Sockets ({n})") for n in (3, 4, 5, 6)),
            (SHAKO, "1 socket", "Sockets (1)"),
            (SHAKO, "2 sockets", "Sockets (2)"),
            (SHAKO, "2os", "Sockets (2)"),
            (SHAKO, "+1 skills", "+1 to All Skills"),
            (SOJ, "10 fcr", "+10% Faster Cast Rate"),
            ("windforce", "10% enemy fire res", "-10% to Enemy Fire Resistance"),
            ("windforce", "10 fcr 5 cold skill damage", "+5% to Cold Skill Damage"),
            ("windforce", "fcr 5 cold skill damage", "+5% to Cold Skill Damage"),
        ):
            with self.subTest(item=item, said=said):
                self.names(said)
                self.planned(self.corrupt(item, said), line)

    def test_a_line_with_two_numbers(self):
        line = "Repairs 1 durability in 4 seconds"
        for said in (line, "repairs 1 durability"):
            with self.subTest(said):
                self.planned(self.corrupt(SHAKO, said), line)
        self.refused(self.corrupt(SHAKO, "repairs 2 durability"), line, "not 2.")

    def test_rolled_as_before(self):
        step = self.planned(self.corrupt("windforce", "28 deadly strike"), "+28%")
        self.assertEqual(list(step.args["changes"]["rolls"].values()), [28])
        ask = self.refused(
            self.corrupt("windforce", "90 deadly strike"), "can be 20 to 30, not 90."
        )
        self.assertEqual(len(ask.choices), 1)

    def test_questions_as_before(self):
        self.refused(self.corrupt(SHAKO, "5 bananas"), "cannot get a corruption like")
        self.refused(self.corrupt("windforce", "10% enemy res"), "Which corruption for")

    def test_separate_socket_count(self):
        for do, op in (("give", "forge_item"), ("equip", "equip_item")):
            with self.subTest(do):
                res = self.new(do, SHAKO, "all res", sockets=2)
                self.planned(res, "All Resistances +20", "2 sockets", op=op)
                # with sockets of its own the item has no socket corruption to offer
                res = self.new(do, SHAKO, "2 sockets", sockets=2)
                self.refused(res, 'cannot get a corruption like "2 sockets"')
        line = "-10% to Enemy Fire Resistance"
        res = self.new("give", "tomb reaver", line, sockets=3)
        self.planned(res, line, "3 sockets", op="forge_item")

    def test_not_named(self):
        for request in (
            "corrupt my windforce with sockets, I am level 90",
            "I am level 90, corrupt my windforce with sockets",
            "corrupt my 1 windforce for sockets",
        ):
            with self.subTest(request):
                res = self.corrupt("windforce", None, request)
                self.planned(res, "Sockets (6)")
        for request in (
            "corrupt my windforce with 2 sockets",
            "corrupt it with 2 sockets on my windforce",
        ):
            with self.subTest(request):
                res = self.corrupt("windforce", None, request)
                self.refused(res, "3, 4, 5 or 6, not 2.")
        self.planned(
            self.corrupt("windforce", None, "corrupt my windforce with 4 sockets"),
            "Sockets (4)",
        )


if __name__ == "__main__":
    unittest.main()
