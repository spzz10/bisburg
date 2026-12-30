"""The base named after the rolls in chat ("a spirit with 30 fcr in a monarch") is where the item is made, not a
part of the last stat."""

from __future__ import annotations

import unittest

from localedit import engine
from localedit.resolve import Resolver

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, EEEEE, Sandbox
except unittest.SkipTest as e:
    BASE_STRINGS, Sandbox, NO_DATA = True, unittest.TestCase, str(e)
else:
    NO_DATA = ""

WHO = "Ninety"
# the trimmed tables have no strings: there a stat is known by its raw key only
FCR, MANA = ("fcr", "mana") if BASE_STRINGS else ("fastercastrate", "maxmana")
FCR_LINE = "30% Faster Cast Rate" if BASE_STRINGS else "30% fastercastrate"
MANA_LINE = "+80 to Mana" if BASE_STRINGS else "+80 maxmana"


@unittest.skipIf(NO_DATA, NO_DATA)
class RollsBeforeBase(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.mgr.template_dir.mkdir(parents=True, exist_ok=True)
        (self.mgr.template_dir / "level1.d2s").write_bytes(EEEEE.read_bytes())
        self.mgr.run(
            "new_character", {"name": WHO, "char_class": "Paladin", "level": 90}
        )
        self.rv = Resolver(self.mgr)

    def read(self, request: str, item="spirit", base: str | None = "monarch", **more):
        if not self.rv.cat.find(item, ("runeword",)).ok:
            self.skipTest(f"no {item} in these tables")
        cmd = {"do": "give", "item": item, **more}
        if base:
            cmd["base"] = base
        chars = self.rv.characters()
        return engine._read(self.rv, request, WHO, True, chars, [cmd], {}).result

    def made(self, request: str, *lines: str, **kw) -> dict:
        """The spec of the one new item, which shows `lines`; no question."""
        res = self.read(request, **kw)
        self.assertEqual([a.question for a in res.asks], [])
        self.assertEqual([s.op for s in res.steps], ["forge_item"])
        spec = res.steps[0].args["spec"]
        self.assertEqual(len(spec["rolls"]), len(lines), spec["rolls"])
        for line in lines:
            self.assertIn(line, res.steps[0].line)
        return spec

    def code(self, base: str) -> str:
        return self.rv.cat.base(base).entry.code

    def test_base_after_the_rolls(self):
        for request, lines in (
            (f"make a spirit with 30 {FCR} in a monarch", (FCR_LINE,)),
            (f"make a spirit with 30 {FCR} in monarch", (FCR_LINE,)),
            (
                f"make a spirit with 30 {FCR} and 80 {MANA} in a monarch shield",
                (FCR_LINE, MANA_LINE),
            ),
            (
                f"make a spirit with 30 {FCR} in a monarch and 80 {MANA}",
                (FCR_LINE, MANA_LINE),
            ),
            (
                f"make a spirit with 30 {FCR} in a monarch 80 {MANA}",
                (FCR_LINE, MANA_LINE),
            ),
        ):
            with self.subTest(request):
                spec = self.made(request, *lines)
                self.assertEqual(spec["base"], self.code("monarch"))

    def test_per_level_life(self):
        spec = self.made(
            "make a fortitude with 101 life in an archon plate",
            "+101",
            item="fortitude",
            base="archon plate",
        )
        self.assertEqual(list(spec["rolls"].values()), [9])
        self.assertEqual(spec["base"], self.code("archon plate"))

    def test_other_orders_as_before(self):
        want = self.made(f"make a spirit monarch with 30 {FCR}", FCR_LINE)["rolls"]
        for request, more in (
            (f"make a spirit in a monarch with 30 {FCR}", {}),
            (f"make a spirit with 30 {FCR} in an ethereal monarch", {"ethereal": True}),
            (f"make a spirit with 30 {FCR} in my stash", {"where": "stash"}),
        ):
            with self.subTest(request):
                self.assertEqual(self.made(request, FCR_LINE, **more)["rolls"], want)

    def test_a_stat_it_lacks_is_named_without_the_base(self):
        res = self.read("make a spirit with 30 ias in a monarch")
        self.assertEqual(res.steps, [])
        self.assertIn('"30 ias"', res.asks[0].question)

    def test_only_the_base_asked_for_is_cut(self):
        for words, base in (
            ("30 fcr in a monarch", None),
            ("30 fcr in an archon plate", "monarch"),
            ("30 fcr in a monarch armor", "monarch"),
            ("5 chance to cast on striking", "monarch"),
            ("30 poison damage in 4 seconds", "monarch"),
            ("5 chance to cast on striking", None),
        ):
            with self.subTest(words, base=base):
                group = words.split()
                self.assertEqual(self.rv._without_base(group, {"base": base}), group)
