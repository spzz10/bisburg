"""A runeword is named and rolled by its socketed runes and base, as the game does
(forge.runeword_row_of_runes), so a planner export that saved another row's 16-bit id reads as the
game shows it: its name, Find in saves and Edit item's roll table. The saved bytes do not change."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from pd2save import itemedit
from pd2save.d2s import Character
from pd2save.items import FLAG_RUNEWORD
from pd2save.ops import SaveManager

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import FIX, STASH, TABLES
except unittest.SkipTest as e:
    FIX, STASH, TABLES, NO_DATA = None, None, None, str(e)
else:
    NO_DATA = (
        ""
        if (FIX / "saves_hiim_s14").is_dir()
        else "the test data lacks saves_hiim_s14"
    )

GAME, EXPORT = "saves_game_s14", "saves_hiim_s14"  # the game's save, the planner export
FILES = ("PaladinHammerdi.d2s", "Phasinghydravid.d2s")


def _runewords(folder: str, name: str) -> list:
    c = Character.parse((FIX / folder / name).read_bytes(), TABLES)
    items = list(c.items.items) + (list(c.merc_items.items) if c.merc_items else [])
    return [i for i in items if i.flag(FLAG_RUNEWORD)]


def _spirit_sword(folder: str):
    return next(i for i in _runewords(folder, FILES[0]) if i.code.strip() == "crs")


@unittest.skipIf(NO_DATA, NO_DATA)
class RunewordByRunesTest(unittest.TestCase):
    def test_export_names_match_the_game_save(self):
        for name in FILES:
            game = [i.name(TABLES) for i in _runewords(GAME, name)]
            export = [i.name(TABLES) for i in _runewords(EXPORT, name)]
            self.assertTrue(game, name)
            # the export lists Phasinghydravid's runewords in another order
            self.assertEqual(sorted(export), sorted(game), name)
            self.assertFalse([n for n in export if n.startswith("runeword #")], name)

    def test_export_reads_the_game_rolls(self):
        def ranges(it):
            rd = itemedit.read_rolls(TABLES, itemedit.decode(it, TABLES))
            return {r.key: (r.lo, r.hi) for r in rd.rolls}

        export, game = _spirit_sword(EXPORT), _spirit_sword(GAME)
        self.assertNotEqual(export.runeword_id, game.runeword_id)
        self.assertTrue(ranges(export))
        self.assertEqual(ranges(export), ranges(game))

    def test_find_in_saves_finds_the_export_spirits(self):
        tmp = Path(tempfile.mkdtemp(suffix="_bisburg"))
        try:
            save = tmp / "Save"
            save.mkdir()
            shutil.copy(FIX / EXPORT / FILES[0], save / FILES[0])
            shutil.copy(STASH, save / STASH.name)
            mgr = SaveManager(
                save, None, tmp / "data", tables=TABLES, game_running=lambda: False
            )
            found = mgr.run("find", {"query": "spirit"})["results"]
            codes = sorted(
                e["code"]
                for e in found
                if e["name"].startswith("Spirit") and e["owner"] == "PaladinHammerdi"
            )
            self.assertEqual(codes, ["crs", "pa3"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_edits_keep_the_saved_id(self):
        sword = _spirit_sword(EXPORT)
        new = itemedit.build(
            TABLES, sword, itemedit.plan(TABLES, sword, {"perfect": True})
        )
        self.assertEqual(new.runeword_id, sword.runeword_id)
        for it in _runewords(GAME, FILES[0]):
            same = itemedit.build(TABLES, it, itemedit.plan(TABLES, it, {}))
            self.assertEqual(same.to_bytes(), it.to_bytes(), it.name(TABLES))


if __name__ == "__main__":
    unittest.main()
