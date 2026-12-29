"""A runeword formed in place on an item of an old save format (101, 102), whose stat fields are narrower: when the
runeword's own stats do not fit, plan() refuses it and names the item line, not the internal stat."""

from __future__ import annotations

import unittest

from pd2save import forge, itemedit
from pd2save.items import (
    FLAG_RUNEWORD,
    build_item,
    column_set,
    parse_item,
    stat_id_bits,
)

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import BASE_STRINGS, TABLES
except unittest.SkipTest as e:
    BASE_STRINGS, TABLES, NO_DATA = False, None, str(e)
else:
    NO_DATA = ""

TOO_WIDE = (  # runeword, base, the line that does not fit
    ("Deception", "ghm", "-50 to Life"),
    ("Zenith", "flb", "Adds 430-500 cold damage"),
    ("Epiphany", "pa1", "Adds 1-1250 lightning damage"),
)
INTERNAL = ("maxhp", "coldmindam", "coldmaxdam", "lightmindam", "lightmaxdam")


@unittest.skipIf(NO_DATA, NO_DATA)
class RunewordSaveWidth(unittest.TestCase):
    def runes(self, name: str) -> list[str]:
        for r in TABLES.runes:
            if (
                r.get("complete", "").strip() == "1"
                and forge.runeword_label(TABLES, r) == name
            ):
                return forge.runes_of(r)
        self.skipTest(f"no complete {name} row")

    def base(self, code: str, sockets: int, ver: int):
        """A plain item with empty sockets, saved in format `ver`."""
        d = itemedit.decode(build_item(TABLES, code, sockets=sockets, ilvl=99), TABLES)
        d.version = ver
        d.id_bits = stat_id_bits(ver)
        raw = itemedit._encode(d, TABLES, ver, column_set(ver))
        it = parse_item(raw, 0, TABLES)[0]
        self.assertEqual(it.version, ver)
        return it

    def forms(self, name: str, code: str, ver: int):
        runes = self.runes(name)
        it = self.base(code, len(runes), ver)
        p = itemedit.plan(TABLES, it, {"fillers": runes})
        self.assertTrue(itemedit.build(TABLES, it, p).flag(FLAG_RUNEWORD))

    def test_too_wide_runeword_is_refused_in_plan(self):
        for name, code, line in TOO_WIDE:
            for ver in (101, 102):
                with self.subTest(name=name, version=ver):
                    runes = self.runes(name)
                    it = self.base(code, len(runes), ver)
                    with self.assertRaises(itemedit.EditError) as e:
                        itemedit.plan(TABLES, it, {"fillers": runes})
                    text = str(e.exception)
                    self.assertTrue(
                        text.startswith(f"{name} cannot be made in this item: "), text
                    )
                    if BASE_STRINGS:
                        self.assertIn(f": {line} is more than", text)
                        for stat in INTERNAL:
                            self.assertNotIn(stat, text)

    def test_the_same_runewords_form_on_newer_formats(self):
        for name, code, _ in TOO_WIDE:
            for ver in (103, 104):
                with self.subTest(name=name, version=ver):
                    self.forms(name, code, ver)

    def test_a_runeword_that_fits_forms_on_an_old_format(self):
        self.forms("Spirit", "uit", 102)


if __name__ == "__main__":
    unittest.main()
