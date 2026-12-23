"""The chat's item names: "wizzy" is Wizardspike, and a short name typed as a possessive ("arreats",
"templars") reaches the item whose table name has that possessive. The last word used to be made singular
before matching, so "arreats" lost its "s" and "templars" read only as Templar Coat; now the player's own
word is tried as a possessive too, and when the plain reading was another single item both are offered.
A plural that is a count ("bers", "tals", "shakos", "pbs") reads as before."""

from __future__ import annotations

import unittest

from localedit import catalog

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import TABLES
except unittest.SkipTest as e:
    TABLES, NO_DATA = None, str(e)
else:
    NO_DATA = ""


@unittest.skipIf(NO_DATA, NO_DATA)
class CatalogPossessive(unittest.TestCase):
    cat = catalog.Catalog(TABLES) if TABLES else None

    def test_wizzy_is_wizardspike(self):
        spike = self.cat.find("wizardspike").entry
        self.assertEqual((spike.name, spike.code), ("Wizardspike", "7dg"))
        for q in ("wizzy", "wizzys"):
            m = self.cat.find(q)
            self.assertEqual((m.entry, m.how), (spike, "alias"), q)

    def test_arreats_is_arreats_face(self):
        m = self.cat.find("arreats")
        self.assertEqual((m.entry.kind, m.entry.code), ("unique", "baa"))
        self.assertEqual(m.choices, [])
        # the kinds asked for still hold
        self.assertIsNone(self.cat.find("arreats", ("set",)).entry)

    def test_templars_asks_between_both_readings(self):
        m = self.cat.find("templars")
        self.assertIsNone(m.entry)
        self.assertEqual(len(m.choices), 2)
        self.assertEqual(
            {catalog.fold(e.name) for e in m.choices},
            {"templars might", "templar coat"},
        )

    def test_plurals_stay_counts(self):
        f = self.cat.find
        self.assertEqual(f("bers").entry.code, "r30")
        self.assertEqual(f("tals").entry.code, "r07")
        self.assertEqual(f("shakos").entry, f("shako").entry)
        self.assertEqual(f("pbs").entry, f("pb").entry)
        self.assertEqual(f("pb").entry.name, "Phase Blade")


if __name__ == "__main__":
    unittest.main()
