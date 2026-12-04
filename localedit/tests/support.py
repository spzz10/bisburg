"""What the tests share: the test data folder, its tables, a sandbox Save folder and the clean-file check."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

FIX = Path(os.environ["BISBURG_TEST_FIXTURES"]) if os.environ.get("BISBURG_TEST_FIXTURES") else None
if FIX is None or not (FIX / "tables_s14").is_dir():
    raise unittest.SkipTest("set BISBURG_TEST_FIXTURES to the test data folder (see localedit/tests/__init__.py)")

from pd2save import tooltip  # noqa: E402
from pd2save.d2s import D2S_MAGIC, STASH_MAGIC, Character, SharedStash, header_check  # noqa: E402
from pd2save.ops import SaveManager  # noqa: E402
from pd2save.tables import load_tables  # noqa: E402

TABLES_DIR = Path(os.environ.get("PD2_TEST_TABLES") or FIX / "tables_s14")
TABLES = load_tables(TABLES_DIR)
BASE_STRINGS = (TABLES_DIR / "string.tbl").is_file()      # a whole table set, not the trimmed one
EEEEE = FIX / "saves_ok" / "eeeee.d2s"
SAVES = [EEEEE, FIX / "saves_ok" / "shteinburgstein.d2s", FIX / "saves_ok" / "shtein1.d2s",
         *sorted((FIX / "saves_game_s14").glob("*.d2s"))]
STASH = FIX / "saves_ok" / "pd2_shared.stash"


def text(key: str) -> str:
    return TABLES.strings.get(key, key)


def base(code: str) -> str:
    return tooltip.clean(TABLES.item_name(code))


def assert_clean(tc: unittest.TestCase, path: Path):
    """The file has a correct size and checksum and parses back to exactly itself."""
    data = path.read_bytes()
    magic = STASH_MAGIC if path.name.endswith(".stash") else D2S_MAGIC
    tc.assertEqual(header_check(data, magic)["problems"], [], path.name)
    obj = (SharedStash if magic == STASH_MAGIC else Character).parse(data, TABLES)
    tc.assertEqual(obj.to_bytes(), data, f"{path.name} does not re-serialise to itself")
    return obj


class Sandbox(unittest.TestCase):
    """A temp Save folder holding copies of the test characters, and a manager on it. Never a real Save folder."""

    running = False

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(suffix="_bisburg"))
        self.save = self.tmp / "Save"
        self.save.mkdir()
        for f in SAVES + [STASH]:
            shutil.copy(f, self.save / f.name)
        self.mgr = SaveManager(self.save, None, self.tmp / "data", tables=TABLES, game_running=lambda: self.running)
        self.name = Character.parse(EEEEE.read_bytes(), TABLES).name

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def char(self, name: str | None = None):
        return assert_clean(self, self.save / f"{name or self.name}.d2s")
