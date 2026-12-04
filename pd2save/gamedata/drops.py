"""Drop chances, computed from the installed build's own tables the way the game rolls them.

Read-only and pure: works on a loaded `Tables` (TreasureClassEx, ItemRatio, MonStats, SuperUniques,
Levels, UniqueItems, SetItems, Sets, ItemTypes, Armor/Weapons/Misc) and never opens a save file.

Where each rule comes from (D2MOO, the reconstruction of the game code):
- Treasure classes as loaded: D2Common DataTbls/MonsterTbls.cpp `DATATBLS_LoadTreasureClassExTxt` and
  `DATATBLS_ParseTreasureClassItem` (an entry is an item code of at most 4 letters, else a treasure class
  defined above it, else a UniqueItems index, else a SetItems index; entries with chance 0 are dropped),
  `DATATBLS_CreateItemTypeTreasureClasses` (the automatic "<type><level>" classes, levels 3..96 by 3).
- The drop itself: D2Game ITEMS/Items.cpp `D2GAME_DropTC_6FC51360` (picks, NoDrop and players, quality
  ratios inherited down the tree, the unique/set/rare/magic rolls with magic find, at most 6 items) and
  `ITEMS_DropTreasureClassById` (treasure class upgrade by monster level).
- Which class a monster uses: D2Game MONSTER/MonsterMode.cpp `MONSTERMODE_DropTreasure`.
- Monster level: D2Game MONSTER/Monster.cpp (MonStats Level, or the area's MonLvlEx in Nightmare/Hell),
  MONSTER/MonsterUnique.cpp (`MONSTERUNIQUE_UMod4_LevelBonus` +3, `MONSTERUNIQUE_UMod16_Champion` -1).
  A super unique's area is where the level presets place it (superunique_areas.py, pd2save.presets, D867.1).
- Which unique or set item a base becomes: D2Game ITEMS/ItemMode.cpp (uniques by rarity among the enabled
  rows of that base with lvl <= item level), ITEMS/ItemsMagic.cpp `ITEMS_RollSetItem`.
- ItemRatio row: D2Common DataTbls/ItemsTbls.cpp `DATATBLS_GetItemRatioTxtRecord`.

What ProjectDiablo.dll changes (DECISIONS 56; read from the S14 build of 2026-11-13, sha256 e7eec256...e903b,
against the stock 1.13c D2Game.dll it patches in memory; addresses are the files' own):
- Unpatched, so counted exactly as above: the TC drop (D2Game 6FC32380), the NoDrop/players arithmetic in it,
  the quality roll (6FC2FC40) with the MF diminishing helper (6FC2E130), the TC-by-level upgrade (6FC32D60) and
  MONSTERMODE_DropTreasure (6FC95680). No patch-table entry lands in them or at the entry of anything they call.
- Patched after the quality roll (D542.2, D579.1): the call that makes each picked item goes to PD2's 103721F0,
  which makes an item whose own type (Items.txt "type", not "type2") is ItemTypes 105 ("map") or one of its kinds
  at quality 2, normal, whatever was rolled (10372279): see MAP_QUALITY_TYPE. Its map-level chances (ethereal,
  a corruption, sockets) change what a dropped item looks like, not whether it drops, so they are not counted.
  PD2's lower NoDrop is in TreasureClassEx itself (the wiki's PD2 NoDrop figures follow from the table rows).
- Patched: the unique pick (6FC2F5CE `jge` -> `jmp`): a UniqueItems row weighs its rarity, not max(rarity, 1),
  so a rarity-0 row is never picked while another candidate weighs more; with every candidate at 0 the game's
  roll of 0 lands on the last one.
- Added: PD2's monster-death hook (D2Game function slot 6FD1A498, which still calls the stock drop after it)
  rolls PD2-only items on every kill, outside any treasure class and the 6-item stop: see PD2_ROLLS.
- Map and corrupted-zone rules (D276.1): the same hook's map branch (extra full drops, map-modifier and
  ear drops, Uber Ancients keys, unique maps), the map bosses' items (10379470), the corrupted zone's rolls and
  PD2's area level (102FC410: maps + map_glob_arealevel, the corrupted zone 85). See MAP_* below; what is still
  not counted is named in each answer (see `_pd2_rules`).
- The dungeon bosses' delayed drops (D303.1): 60 / 30 items of T4FinalMapBoss / T4MidMapBoss through 103727F0,
  the stock TC drop 3 items a call with the boss as its own "player" (MF 0, party 1). See DUNGEON_BOSS_DELAYED.
- PD2's hooks on D2Common's stat getter (10973) and setter (10887) leave the values the drop reads as they are
  (D277.1): the getter hook changes only stats 183/184/478 and the elemental damage stats 48-58, the setter
  hook calls the stock setter. MF (stat 80) and the monster's player count (stat 100) are the game's own.
- PD2's per-kill rolls count a different "players" from the TC drop: pGame+0x90, D2Game's player GUID counter
  (every player character that has entered the game, never lowered when one leaves; more than 8 counts as 1).
  In single player that is 1 whatever /players says. Input `joined` (D277.1).
- PD2's per-monster death scripts (D302.1): a switch on the class id (10378DF0, 52 classes) that the hook runs
  first: Uber Souls, uber and map bosses' items, Rathma, Lucion, invaders, the Summoner's maps. See DEATH_SCRIPTS.
  The Djinn and Zoltun Kulle bosses' script schedules the same delayed drop as the dungeon bosses': 60 items of
  the boss's own TreasureClass1(H) (D364.1).
- The Uber Ancients' reward (D363.1): 44 + rand() % 22 items of UberAncients through 103728B0, 3 items a call
  like the dungeon bosses' delayed drops. See UBER_ANCIENTS_REWARD.
"""

from __future__ import annotations

import re
from fractions import Fraction

from ..tables import Tables, shared_base
from ..tooltip import clean
from .common import DIFF_SUFFIX, DIFFICULTIES, best_matches, difficulty_index, norm, num, score, text
from .monsters import spawns_from_list
from .superunique_areas import AREAS as SU_AREAS

# D2GAME_DropTC_6FC51360: a monster's drop stops after this many items (nMaxItems = 6 when the
# caller passes none, as MONSTERMODE_DropTreasure does).
MAX_ITEMS = 6
# D2GAME_DropTC_6FC51360 keeps the treasure classes being picked on a stack of 64.
MAX_DEPTH = 64
# DATATBLS_CreateItemTypeTreasureClasses: "<type><level>" for level 3, 6 ... 96.
AUTO_STEP, AUTO_MAX = 3, 96
# ITEMTYPE_MISSILE_POTION (D2Items.h) = ItemTypes row 38, code "tpot" in this build: the automatic
# classes leave it out of every type but its own; ITEMS_GetQuestFromItemId leaves it out of "uber".
MISSILE_POTION = "tpot"
# ITEMS_RollSetItem: set 29 (Sets.txt row, the Cow King's set) only drops from MONSTER_HELLBOVINE
# (MonStats row "hellbovine").
COW_SET_ID, HELLBOVINE = 29, "hellbovine"
# Level bonuses of unique/champion monsters: every unique and super unique gets MonUMod 4
# "leveladd" (+3, MONSTERUNIQUE_UMod4_LevelBonus); a champion's MonUMod 16 "champion" takes 1 off
# (MONSTERUNIQUE_UMod16_Champion), so champions are +2. A rolled champion of type berserk (MonUMod 39)
# never runs row 16 and keeps the +3 (D734.1, entry unique-and-champion-monster-level-bonus; D748.2).
LEVEL_BONUS = {"normal": 0, "quest": 0, "champion": 2, "berserk": 3, "unique": 3, "superunique": 3}
KINDS = ("normal", "champion", "berserk", "unique", "quest")
# ItemRatio version the expansion game asks for (D2GAME_DropTC_6FC51360 passes 100).
RATIO_VERSION = 100

# --- ProjectDiablo.dll per-kill rolls (S14 build of 2026-11-13; DECISIONS 56) --------------------------
# The death hook (ProjectDiablo.dll 10379A40) rolls each item below on every monster kill. The chance
# parameters are TreasureClassEx rows addressed by row number (the hook adds the row to the class id of
# MonStats "TCStartDontUseOrChange"'s TreasureClass1, i.e. the first row "Gold"), plus the difficulty for
# the per-difficulty ones. The roll (10375F50) is rand % (S * U') < 1 outside maps, where U = the row's
# Unique column (no roll unless 1..65534), S = its Set column (1 unless 2..65534), and with more than one
# player U' = U * T[players] // 127, players = pGame+0x90 (see `joined`). Each entry: item code, first row, per difficulty, expected row name
# (checked, so a table that moved the rows is reported instead of counted), condition.
PD2_ROLLS = (
    ("lbox", 998, True, "Larzuk Puzzlebox N", None),
    ("lpp", 1001, True, "Larzuk Puzzlepiece N", None),
    ("rkey", 1004, True, "SkeletonKey N", None),
    ("rid", 1007, True, "Horadric ID Book N", None),
    ("rtp", 1010, True, "Horadric TP Book N", None),
    ("llmr", 1013, True, "Lillith Mirror N", None),
    ("lsvl", 1016, True, "Vial of Lightsong N", None),
    ("imrn", 1039, True, "Demonic Cube N", None),
    ("rtmo", 1022, True, "Rathma Jawbone N", "undead"),      # D2Common 10239: MonStats lUndead/hUndead
    ("lucd", 1032, True, "lucdN", "demon"),                  # D2Common 10255: MonStats demon
    ("lucb", 1028, True, "lucbN", "pandemonium"),            # Levels Id 125-127
    ("wss", 1019, False, "Corrupted Zone", "corrupted"),     # only in the game's corrupted zone
    ("lucc", 1031, False, "lucc", "corrupted"),
)
# ProjectDiablo.dll 10375F20 reads [10445234 + 4 * players]: the Unique scale per players count 1..8
# (.rdata 10445238..10445254).
PD2_PLAYER_SCALE = (127, 125, 123, 121, 119, 117, 115, 113)
PANDEMONIUM = (125, 126, 127)
# ProjectDiablo.dll 1037C580: the hook's map areas are Levels Id 137-210 except 202-206.
MAP_AREAS = (137, 210, (202, 203, 204, 205, 206))
# ProjectDiablo.dll 10372279 (in 103721F0, the TC drop's item maker; D542.2, D579.1): an item whose ItemsTxt
# type (+0x11E, the "type" column only) is this ItemTypes row or one of its kinds (D2Common 11034 through 10308130,
# Equiv1/Equiv2) is made at quality 2 (normal). Row number without the "Expansion" divider, expected code (checked,
# like PD2_ROLLS: a table that moved its rows gets no rule rather than a wrong one).
MAP_QUALITY_TYPE = (105, "map")
COND_TEXT = {"undead": "undead monsters only", "demon": "demons only",
             "pandemonium": "Pandemonium areas only (Levels 125-127)",
             "corrupted": "only in the corrupted zone"}

# --- ProjectDiablo.dll map and corrupted-zone rules (same build; D276.1) --------------------------------
# Map areas per tier (Levels Id): the std::set globals the death hook's context builder (10376110) tests the
# area against, filled by static initialisers: T1 101992E0 (set 105DEB18), T2 101993C0 (105DEBF4), T3 101994A0
# (105DEB08), 4 = dungeons 10199570 (105DEA8C), 5 = unique maps 10199690 (105DEC04; no drop rule reads it).
MAP_TIERS = {1: (143, 145, 146, 148, 151, 155, 158, 167, 169, 208),
             2: (141, 142, 150, 156, 160, 174, 175, 193, 209, 210),
             3: (139, 144, 147, 149, 154, 170, 190, 191, 201),
             4: (152, 153, 164, 165, 171, 172, 186, 187),
             5: (176, 177, 178, 179, 180, 181, 182, 183, 184, 192, 194, 195, 196, 197, 198, 199, 200)}
# 10379F11: a kill in Djinn's Domain (Levels 197-199) always gets one more full drop.
DJINN_AREAS = (197, 198, 199)
# 1037C8F0 (area -> map item): the T1 maps, which the corrupted zone's roll picks from evenly (1037A335).
T1_MAP_CODES = {143: "t11", 145: "t21", 146: "t34", 148: "t22", 151: "t24", 155: "t36", 158: "t33",
                167: "t14", 169: "t26", 208: "t18"}
# 10381580: the unique-map roll gives one of these 8 (rand & 7, areas 176 181 183 180 192 195 197 200).
UNIQUE_MAP_CODES = ("t51", "t52", "t53", "t55", "t54", "t56", "t57", "t58")
# 103815A5 on: each case makes its code as a unique (quality 7, item maker 1036EC30 at 103815DA) from a fixed
# UniqueItems row, in case order, so the made map is that row with no unique-quality roll of its own (D1506.1).
UNIQUE_MAP_ROWS = (432, 433, 436, 453, 452, 472, 478, 482)
# Map bosses by class id (the MonStats row number without the "Expansion" divider, as _Data.mon_rows counts it;
# not hcIdx, which on build d966904eb5022c2e leaves the row number from class 1198 fallen1Nakrul on, D1253.2),
# with the Id expected there (checked, like PD2_ROLLS): the sets the context builder tests the killed monster's
# class against. "a".."d" also take the unique-map roll from row 1021 instead of 1020 (10379E48); all six count as
# bosses for skirmish (context +0x48).
MAP_BOSSES = {
    "a": ((861, "IceBoss"), (879, "torajanBoss"), (870, "TombBoss"), (893, "act2hireTraitorBoss"),
          (746, "megademonboss"), (996, "westmarchMapBoss"), (750, "unravelerboss"), (915, "spiderboss"),
          (1242, "PoisonedWellBoss"), (997, "doomknight3LibraryBoss")),               # T1: 10199350, +0x20
    "b": ((1026, "lernaeanhydra2"), (800, "ArcaneBoss"), (1025, "AshenBoss"), (894, "archerBoss"),
          (884, "SewerBoss"), (963, "CanyonBoss"), (882, "ThroneBoss"), (1149, "TortureHallsBoss"),
          (1240, "DarkTempleBoss"), (1243, "DescentBoss")),                           # T2: 10199430, +0x28
    "c": ((826, "CowBoss"), (998, "leoricMapBoss"), (883, "SiegeBoss"), (809, "BastionBoss"),
          (1121, "DemonRoadBoss"), (1122, "SkovosBoss"), (755, "baalminionboss"), (964, "MarketBoss")),  # T3, +0x30
    "d": ((747, "fingermageboss"), (1000, "siegebeastMapBoss"), (1103, "KanemithBoss")),  # dungeon final, +0x38
    "e": ((743, "willowispboss"), (1104, "RadamentBoss"), (1105, "SharpToothBoss")),     # dungeon first, +0x3c
    "f": ((1058, "ZharTheMad"), (1061, "ZharMiniBossBigHead"), (1062, "ZharMiniBossBaboon"),
          (1063, "ZharMiniBossCantor"), (1060, "WarlordOfBlood"), (1096, "Rakanoth"), (1094, "Iskatu"),
          (1148, "ImperialPalaceMiniBoss"), (1166, "ImperialPalaceBoss"), (1164, "ImperialPalaceBossMinion"),
          (1175, "CityofUrehMiniBoss"), (1174, "CityofUrehBoss")),                    # unique maps, +0x44
}
_map_boss_classes_memo: list = [None, frozenset()]


def _map_boss_classes() -> frozenset:
    """MAP_BOSSES' class ids, worked out again only when MAP_BOSSES is another table (a test's)."""
    if _map_boss_classes_memo[0] is not MAP_BOSSES:
        _map_boss_classes_memo[:] = [MAP_BOSSES, frozenset(c for rows in MAP_BOSSES.values() for c, _ in rows)]
    return _map_boss_classes_memo[1]


# 10379470: items a map boss rolls on its own (rand % n < 1; no players scale, no skirmish doubling).
MAP_BOSS_ITEMS = {"a": (("dcbl", 11),), "b": (("dcbl", 25), ("scrb", 15)), "c": (("dcbl", 15), ("scrb", 15)),
                  "d": (("dcbl", 20), ("scrb", 6))}
# 10379470 then schedules (event 7, next frame) the dungeon bosses' delayed drops through 103727F0 (D303.1):
# "d" 60 items of row 0x40c, "e" 30 of row 0x40b (1037F4A0, the same row helper as the Uber keys). Each call
# runs the stock TC drop (D2Game 6FC32380, through the thunk at 1030F130) on that row as it is (no upgrade by
# level), with the boss as both pMonster and pPlayer, quality 0, item level = the boss's level (D2Game
# 6FC2E5D0: stat 12) and at most 3 items; it subtracts what dropped and comes back 5 frames later until the
# count reaches 0 or below (so 60-62 / 30-32 items; a call that drops nothing just comes back).
DUNGEON_BOSS_DELAYED = {"d": (60, 1036, "T4FinalMapBoss"), "e": (30, 1035, "T4MidMapBoss")}
DELAYED_PER_CALL = 3
# The Uber Ancients' reward (D363.1), scheduled by their death script (10376C00) when the last of the three
# dies: items of row 0x3b6 through 103728B0, the same loop as 103727F0 above (the stock TC drop, 3 items a
# call, the count lowered by what dropped, again 5 frames later until it is 0 or below). The count is
# 12 n + 8 + rand() % (6 n + 4) with n = the Ancients dead, and the script only runs with all three summoned
# (pGame+0x2628 bits 2|4|8, set by 103667B0, which sets 0x10 when all are) and all three dead (bits
# 0x20|0x40|0x80): n = 3, so 44 + rand() % 22 = 44..65. The drop's monster and player unit is the arena's
# object 0x250, so MF 0, a party of 1, and item level = its level's (D2Game 6FC2E5D0: the stock area level of
# the object's room; the script itself names the level, 0xa8).
UBER_ANCIENTS = 3
UBER_ANCIENTS_REWARD = (950, "UberAncients")
UBER_ANCIENTS_COUNT = (12 * UBER_ANCIENTS + 8, 6 * UBER_ANCIENTS + 4)      # 44 + rand() % 22
UBER_ANCIENTS_LEVEL = (168, "Uber Ancients")
# Rows the map branch rolls (number, expected name), like PD2_ROLLS: Uber Ancients keys by tier (10379DA0),
# unique maps (10379E3C) and the corrupted zone's T1 map (1037A319).
UBER_KEYS = {1: ("ubaa", 1025, "UberAncients T1"), 2: ("ubab", 1026, "UberAncients T2"),
             3: ("ubac", 1027, "UberAncients T3")}
UNIQUE_MAP_ROW, UNIQUE_MAP_BOSS_ROW = (1020, "Unique Map Monsters"), (1021, "Unique Map MapBoss")
CORRUPTED_T1_ROW = (1042, "Corrupted Zone T1 Maps")
# Monster stats the map branch reads (D2Common 10973 on the killed monster), id and ItemStatCost name.
# The map's own value arrives unchanged: PD2 copies it onto every monster of the map (D304.1).
STAT_DROPBONUS = (273, "map_glob_dropbonus")      # rand % 100 < value: one more full drop (10379F33)
STAT_SKIRMISH = (493, "map_glob_skirmish_mode")   # > 0: rolls x2 and a full drop (bosses: 25%), 103763A1
# Extra treasure class drops (rand % 100 < value * the skirmish factor), stat id, name, row, row name:
# 10379F59-1037A0FD, the (stat, row) table at 1044ED20 (ears and class items), 1037A178, 1037A1EA.
MAP_MOD_DROPS = ((494, "map_mon_dropjewelry", 982, "MapStat DropJewelry"),
                 (495, "map_mon_dropweapons", 983, "MapStat DropWeapons"),
                 (496, "map_mon_droparmor", 984, "MapStat DropArmor"),
                 (497, "map_mon_dropcrafting", 985, "MapStat DropCrafting"),
                 (279, "zon_ear_drops", 1114, "Amazon Ear Drop"),
                 (280, "sin_ear_drops", 1129, "Assassin Ear Drop"),
                 (281, "barb_ear_drops", 1108, "Barb Ear Drop"),
                 (285, "map_mon_dropclassitems", 1139, "Druid Ear Drop"),
                 (282, "necro_ear_drops", 1100, "Necro Ear Drop"),
                 (283, "paladin_ear_drops", 1091, "Paladin Ear Drop"),
                 (284, "sorc_ear_drops", 1095, "Sorc Ear Drop"),
                 (502, "map_mon_dropcharms", 986, "MapStat DropCharms"),
                 (506, "map_mon_dropjewels", 988, "MapStat DropJewels"))
# 102FC410 (PD2's area level, called for every NM/Hell non-boss spawn at D2Game 6FCCFF0B): a map adds its
# map stat with ItemStatCost Divide 2001 (category 2, key 1: map_glob_arealevel); the corrupted zone is 85.
AREA_LEVEL_DIVIDE = "2001"
CORRUPTED_LEVEL = 85
MAX_MAP_MODS = 16
# --- ProjectDiablo.dll per-monster death scripts (same build; D302.1) -------------------------------------
# 10378DF0: a switch on the killed monster's class id (52 classes), called by the death hook (1037A3FF) after
# the context builder and before everything else. It returns 1 -> the hook returns at once: neither PD2's own
# rolls nor the stock death (D2Game 6FC96270 -> 6FC95900 -> MONSTERMODE_DropTreasure, the normal drop) run;
# 2 -> PD2's own rolls and map rules (103791E0..10379A40) are skipped, the normal drop runs; 0 -> all run.
# Every script that can return 1 does so only on a failure exit (the monster has no room, no data tables, or
# 20 failed unique picks), so no script ends the normal drop in play. Helpers: 1036EC30 drops an item by code
# (quality 7 = unique: the game then picks the unique of that base as for any unique drop), 10384240 and
# 103721F0 drop a given UniqueItems row (row + 1 in the drop struct's +0x40, the field that makes 10384240's
# Overlord's Helm row 402 and not Giantskull), 1036F390 = the unit's own seed, [103DE5B8] = CRT rand()
# (0..32767), 1030F130 = D2Game 6FC32380 (the TC drop, MF and NoDrop as usual), 1037F4A0 = TreasureClassEx row.
# pGame+0x1DF4 is the map's type or random event: set from the map opened (Zhar 0x1E, Hellcaves 0x1F, ...) or
# rolled at game start (rand()%12 at 10383D1F: Summoner 0xC, shadows 0x10, Guardian of Fate 0x13, invaders
# 0x14); a script whose monster only lives there always meets its gate. pGame+0x2629 = the uber_difficulty
# stat (ItemStatCost 185) of the item that opened UberDiabloLvl / Necropolis Jungle / Lucion Arena (1038335A).
# 10378C30 (DjinnLightBoss, DjinnDarkBoss, TombEventBoss = Zoltun Kulle; D364.1): no gate. It reads the word at
# +0x96 of the killed monster's MonStats record (D2Common's field table: TreasureClass1(H), whatever the
# difficulty) and, when that is a treasure class, schedules 103727F0 with count 0x3c on it, event 7, next
# frame: the dungeon bosses' delayed drop (D303.1) on another row.
DJINN_DELAYED_ITEMS = 60
# ShadowRathma (MonStats 922 nihlathakMap, map event 11; D1034.4, brain superunique-areas-of-code-spawns): not in
# the switch but in the death hook's earlier class test 10376050 (called at 1037A3E8), on every death of it, its
# removal after wave 45 too (10356E70 turns the stock drop off and puts it in Death). It drops a Splinter (Misc
# rtmv) as quality 7 at item level 131 (1036EC30 at 1037608D) and schedules 103727F0 at the next frame with a
# count of 20 + rand() % 5 on TreasureClassEx row 951 (1037F4A0 of 0x3B7, 103760C5): calls of the TC drop, 3
# items each, MF 0, at its own level, until the count is used up.
SHADOW_RATHMA_DELAYED = ((951, "ShadowOfMendeln"), (20, 5))
SHADOW_RATHMA_SPLINTER = ("rtmv", 7, 131)
# The Shadows event (103781E0, D365.1): while pGame+0x2628 is 2..49 a killed shadow rolls seed % 2400 <
# 1000 // n for its key (quality 7, item level 130), n = byte +0x2F + byte +0x30 of its MonStats record
# ([[pUnit+0x14]]; D2Common's MonStats field table puts MinGrp at 0x2F and MaxGrp at 0x30: 6FDAAE00,
# 6FDAAE2B), a sum of 0 counted as 1. Each key adds 1 to pGame+0x2628; at 8 (six keys) 1036EBA0 sets it to
# 50 and removes the shadows, so the roll is always open for a shadow that can be killed.
SHADOW_KEY_ROLL = (1000, 2400)
UNIQUE_PICK_TRIES = 20      # 10377020 / 10378C80: rand() % rows, up to 20 times, until a row qualifies
# The Ureh boss (103772E0, D362.1): each of its 3 passes sets a counter to 0x28 and decrements it before every
# pick (10377370-10377383), so 39 picks at most. A picked row counts when it passes Warlord's three tests
# (103773C9-103773DF) and its base's ItemsTxt record (D2Common #10450 by the row's code, 103773B7) has byte
# +0x138 > 0 (103773C0). D2Common's Items field table puts "gemsockets" at 0x138 (6FDC954E-6FDC9567).
UREH_PICK_TRIES = 39


def _ds(mon_id, handler, does, *effects):
    return {"id": mon_id, "handler": handler, "does": does, "effects": effects}


def _items(label, chance, outcomes, when=None):
    """One roll: `chance` (a Fraction, or f(diff, u) -> Fraction) of one of `outcomes`: (share, code,
    quality, item level, forced UniqueItems row or None, expected unique name)."""
    return ("items", label, chance, outcomes, when)


def _crt(n: int, k: int = 0) -> Fraction:
    """rand() % n == k for the CRT's rand() (0..32767)."""
    return Fraction(len(range(k, 32768, n)), 32768)


_F1 = Fraction(1)
_UBER_SOUL = lambda n: (lambda diff, u: Fraction(1, n) if diff == 2 else Fraction(0))   # noqa: E731
_TRIST = "dropped by the last of the three Uber Tristram bosses to die (pGame+0x2628 bits 0x10|0x20|0x40)"
_TRIST_ITEMS = (_items("Hellfire Torch base", _F1, ((_F1, "cm2", 7, 130, None, None),), "last"),
                _items("Uber Horn", _F1, ((_F1, "dcho", 7, 130, None, None),), "last"))
_INV = ((1049, "InvaderGloves"), (1051, "InvaderBelt"), (1050, "InvaderBoots"), (1052, "InvaderRing"),
        (1052, "InvaderRing"), (1053, "InvaderAmulet"))


def _inv(ear, rows, branches=((_F1, ()),)):
    """An invader (103782C0, invasion event 0x14): its ear (normal, item level = its level), one item from each
    TC row (each call Picks 1 and at most 1 item, killer's MF), then one of `branches`."""
    return (_items("invader ear", _F1, ((_F1, ear, 2, None, None, None),)),
            ("tcs", "invader gear", tuple((sh, _INV + rows + more) for sh, more in branches)))


_R = lambda *rows: tuple(rows)   # noqa: E731
DEATH_SCRIPTS = {
    156: _ds("andariel", "10377B30", "counts the kill for the player"),
    211: _ds("duriel", "10377B60", "counts the kill for the player"),
    242: _ds("mephisto", "10377B90", "Hell: an Uber Soul, seed % 56 < 1",
             _items("Uber Soul (Hell)", _UBER_SOUL(56), ((_F1, "dcso", 7, 130, None, None),))),
    243: _ds("diablo", "10377C10", "Hell: an Uber Soul, seed % 21 < 1",
             _items("Uber Soul (Hell)", _UBER_SOUL(21), ((_F1, "dcso", 7, 130, None, None),))),
    544: _ds("baalcrab", "10377C90", "Hell: an Uber Soul, seed % 13 < 1",
             _items("Uber Soul (Hell)", _UBER_SOUL(13), ((_F1, "dcso", 7, 130, None, None),))),
    704: _ds("ubermephisto", "10377780", _TRIST, *_TRIST_ITEMS),
    705: _ds("uberdiablo", "10377780", _TRIST, *_TRIST_ITEMS),
    709: _ds("uberbaal", "10377780", _TRIST, *_TRIST_ITEMS),
    706: _ds("uberizual", "10377870", "always Mephisto's Brain",
             _items("Mephisto's Brain", _F1, ((_F1, "mbr", 7, 130, None, None),))),
    707: _ds("uberandariel", "103778A0", "always Diablo's Horn",
             _items("Diablo's Horn", _F1, ((_F1, "dhn", 7, 130, None, None),))),
    708: _ds("uberduriel", "103778D0", "always Baal's Eye",
             _items("Baal's Eye", _F1, ((_F1, "bey", 7, 130, None, None),))),
    743: _ds("willowispboss", "10377960", "closes the dungeon's event state; no drop"),
    789: _ds("uberdiablonew", "10376440", "always Annihilus; with uber_difficulty 1 or more, seed % 200 < 1 then "
             "seed % 5: one of five uber uniques",
             _items("Annihilus base", _F1, ((_F1, "cm1", 7, 130, None, None),)),
             _items("uber unique (uber_difficulty >= 1)",
                    lambda diff, u: Fraction(1, 200) if u >= 1 else Fraction(0),
                    ((Fraction(1, 5), "utb", 7, 131, None, None), (Fraction(1, 5), "uh9", 7, 131, 402, "Overlords Helm"),
                     (Fraction(1, 5), "uth", 7, 131, None, None), (Fraction(1, 5), "7qr", 7, 131, None, None),
                     (Fraction(1, 5), "7bs", 7, 131, None, None)), "uber")),
    881: _ds("torajanBossMaggot", "-", "returns 2: no PD2 rolls or map rules for it", ("skip_pd2",)),
    1095: _ds("IskatuVermin", "-", "returns 2: no PD2 rolls or map rules for it", ("skip_pd2",)),
    919: _ds("summonerMap", "10377D10", "the Summoner map event (0xC), first kill: maps from Map Tier 1-3 by the "
             "area's tier and rand() % 10 < 1 for a unique map; opens a portal",
             ("tier_tcs", "maps by the area's tier", {1: (3, 2, 1), 2: (1, 3, 2), 3: (1, 2, 3)},
              ((54, "Map Tier 1"), (55, "Map Tier 2"), (56, "Map Tier 3"))),
             _items("unique map", _crt(10),
                    tuple((Fraction(1, 8), c, 7, 131, None, None) for c in ("t51", "t52", "t53", "t55", "t54",
                                                                         "t56", "t57", "t58")), "first")),
    933: _ds("rathmaBone", "10376840", "opens the way on (no drop; it has no treasure class)"),
    934: _ds("rathmaPoison", "103767D0", "opens the way on (no drop; it has no treasure class)"),
    935: _ds("rathmaBoneClone", "103768B0", "the second clone to die: a Corrupted Worldstone Shard, seed % "
             "(50 - 6 x uber_difficulty) < 1 for an unlimited ID/TP book or key, and with uber_difficulty 1 or "
             "more rand % 200 < 1 for one of three Rathma uniques",
             _items("Corrupted Worldstone Shard", _F1, ((_F1, "cwss", 7, 130, None, None),), "last"),
             _items("unlimited book or key", lambda diff, u: Fraction(1, 50 - 6 * u),
                    tuple((Fraction(1, 3), c, 7, 131, None, None) for c in ("rid", "rtp", "rkey")), "last"),
             _items("Rathma unique (uber_difficulty >= 1)",
                    lambda diff, u: Fraction(1, 200) if u >= 1 else Fraction(0),
                    tuple((Fraction(1, 3), c, 7, 131, None, None) for c in ("ram", "rar", "rbe")), "last")),
    945: _ds("treasurefallenMap", "10378D80", "nine more full drops of its own treasure class (one per 10% of "
             "life lost while hit, the rest at death: 1035A430, 10384440; a think at life % 0 makes a tenth)",
             ("full", 9, 1)),
    989: _ds("uberancientbarb1", "10376C00", "the last Uber Ancient to die: 44 + rand() % 22 items of "
             "UberAncients (row 950; 3 a call until that many have dropped, MF 0, the arena's area level) and "
             "three Standards of Heroes", *(
                 (_items("Standard of Heroes", _F1, ((_F1, "std", 7, 130, None, None),), "last"),) * 3),
             ("reward", "the Uber Ancients' reward items", UBER_ANCIENTS_REWARD, UBER_ANCIENTS_COUNT,
              UBER_ANCIENTS_LEVEL)),
    993: _ds("shadowofhate", "103781E0", "the Shadows event (0x10): Pandemonium Key 2, seed % 2400 < 1000 / n, "
             "n = its MonStats MinGrp + MaxGrp; the event ends at its sixth key",
             ("grp_items", "Pandemonium Key 2", "pk2")),
    1058: _ds("ZharTheMad", "10376F10", "in his map (0x1E): a magic Grand Charm (item level 99) with a random "
              "affix from his list",
              _items("magic Grand Charm", _F1, ((_F1, "cm3", 4, 99, None, None),))),
    1061: _ds("ZharMiniBossBigHead", "10376E30", "in Zhar's map: rand() % 2 < 1 for a magic Grand Charm "
              "(item level 90)", _items("magic Grand Charm", _crt(2), ((_F1, "cm3", 4, 90, None, None),))),
    1060: _ds("WarlordOfBlood", "10377020", "in his map (Hellcaves, 0x1F): 2 + rand() % 2 uniques; each picks a "
              "UniqueItems row at random (enabled, rarity >= 1, level 1-99), makes a unique of its base (item "
              "level 99, unidentified)", ("random_uniques", ((_crt(2, 0), 2), (_crt(2, 1), 3)), False, 99, UNIQUE_PICK_TRIES, False)),
    1174: _ds("CityofUrehBoss", "103772E0", "in its map (0x23): 3 uniques; each picks a UniqueItems row at random "
              "(enabled, rarity >= 1, level 1-99, and a base with gemsockets of 1 or more), makes a unique of its "
              "base (item level 99, unidentified) and gives it sockets (1-2, or 2-4 on a two-handed base, up to "
              "what the base holds)", ("random_uniques", ((_F1, 3),), False, 99, UREH_PICK_TRIES, True)),
    1064: _ds("GuardianOfFate", "103780F0", "its event (0x13): ends the event, removes its pillars; no drop"),
    1094: _ds("Iskatu", "10377560", "in its map (0x20): a Rainbow Facet, UniqueItems row 392 + rand() % 8",
              _items("Rainbow Facet", _F1, tuple((Fraction(1, 8), "jew", 7, 99, r, "Rainbow Facet")
                                                 for r in range(392, 400)))),
    1096: _ds("Rakanoth", "10377500", "opens a portal; no drop"),
    1104: _ds("RadamentBoss", "10377AA0", "closes the dungeon's event state; no drop"),
    1105: _ds("SharpToothBoss", "10377900", "closes the dungeon's event state; no drop"),
    1112: _ds("Lucion", "103765D0", "with uber_difficulty 1-3: a Demonic Cube, seed % ((4 - u) x 25) < 1",
              _items("Demonic Cube (uber_difficulty 1-3)",
                     lambda diff, u: Fraction(1, (4 - u) * 25) if 1 <= u <= 3 else Fraction(0),
                     ((_F1, "imrn", 7, 130, None, None),), "uber")),
    1148: _ds("ImperialPalaceMiniBoss", "10377620", "in its map (0x22): a Puzzlepiece; opens a portal",
              _items("Puzzlepiece", _F1, ((_F1, "lpp", 7, 130, None, None),))),
    1166: _ds("ImperialPalaceBoss", "103776E0", "in its map (0x22): a Puzzlebox",
              _items("Puzzlebox", _F1, ((_F1, "lbox", 7, 130, None, None),))),
    1194: _ds("NaKrulBoss", "10378C80", "3 uniques, each a UniqueItems row picked at random (enabled, rarity "
              ">= 1, level 1-99) and dropped as that row, always ethereal on a weapon or armour base with "
              "durability (drop flag 4, D1036.7)", ("random_uniques", ((_F1, 3),), True, None, UNIQUE_PICK_TRIES, False)),
    1195: _ds("DjinnLightBoss", "10378C30", "60 more items of its TreasureClass1(H) (MonStats +0x96, on every "
              "difficulty) over the next seconds, 3 at a time, with MF 0 (103727F0)",
              ("delayed", DJINN_DELAYED_ITEMS, "TreasureClass1(H)")),
}
DEATH_SCRIPTS[922] = _ds("nihlathakMap", "10376050", "a Splinter (quality 7, item level 131) and 20-24 more items of "
                         "TreasureClassEx ShadowOfMendeln over the next seconds, 3 at a time, with MF 0 (103727F0)",
                         _items("Splinter", _F1, ((_F1, *SHADOW_RATHMA_SPLINTER, None, None),)),
                         ("delayed_count", "20-24 delayed items of ShadowOfMendeln", *SHADOW_RATHMA_DELAYED))
DEATH_SCRIPTS[990] = dict(DEATH_SCRIPTS[989], id="uberancientbarb2")
DEATH_SCRIPTS[991] = dict(DEATH_SCRIPTS[989], id="uberancientbarb3")
DEATH_SCRIPTS[936] = dict(DEATH_SCRIPTS[935], id="rathmaPoisonClone")

# One fight, one reward (D1582.1): the three Uber Ancients have no treasure class of their own, and their death script
# (10376C00, D363.1) drops the reward once, when the last of the three dies; so a drop ranking shows the fight as one
# row whose chance is per fight, not three rows "per kill". (fight slug, its name, the class ids); the slug and name
# are fights.UBER_FIGHTS's (a test holds them equal), the boss fight page /bosses/<slug>.
ONE_REWARD_FIGHTS = (("uber-ancients", "Uber Ancients", (989, 990, 991)),)


def one_reward_fights(t: Tables) -> dict:
    """MonStats Id (lower case) -> (fight slug, fight name) for each ONE_REWARD_FIGHTS fight this table set has as
    the code expects it: every class row the death script's Id, and none with a treasure class of its own (a row
    with one would drop per kill, so its fight is left as single rows)."""
    rows = _data(t).mon_rows
    out = {}
    for slug, name, classes in ONE_REWARD_FIGHTS:
        ids = []
        for c in classes:
            r = rows[c] if c < len(rows) else None
            if r is None or r.get("Id", "").strip() != DEATH_SCRIPTS[c]["id"] or any(
                    r.get(f"TreasureClass{k}{s}", "").strip() for k in (1, 2, 3, 4) for s in DIFF_SUFFIX):
                break
            ids.append(DEATH_SCRIPTS[c]["id"].lower())
        else:
            out.update({i: (slug, name) for i in ids})
    return out

for _c, _id, _k in ((994, "shadowofterror", "1"), (995, "shadowofdestruction", "3")):
    DEATH_SCRIPTS[_c] = dict(DEATH_SCRIPTS[993], id=_id, does=DEATH_SCRIPTS[993]["does"].replace("2", _k, 1),
                             effects=(("grp_items", "Pandemonium Key " + _k, "pk" + _k),))
for _c in (1062, 1063):
    DEATH_SCRIPTS[_c] = dict(DEATH_SCRIPTS[1061], id={1062: "ZharMiniBossBaboon", 1063: "ZharMiniBossCantor"}[_c])
DEATH_SCRIPTS[1196] = dict(DEATH_SCRIPTS[1195], id="DjinnDarkBoss")
DEATH_SCRIPTS[1241] = dict(DEATH_SCRIPTS[1195], id="TombEventBoss")
for _c, _id, _ear, _rows, _br in (
        (1183, "InvaderAmazon", "ivez", _R((1062, "InvaderCirclets"), (1046, "InvaderBodyAll")),
         ((_crt(4, 0), _R((1060, "InvaderAmazon2hSpear"))),
          (_crt(4, 1), _R((1056, "InvaderAmazonBow"), (1057, "InvaderAmazonQuiver"))),
          (_crt(4, 2), _R((1058, "InvaderAmazonCrossbow"), (1059, "InvaderAmazonBolt"))),
          (_crt(4, 3), _R((1061, "InvaderAmazon1hJavelin"), (1055, "InvaderGenericShield"))))),
        (1184, "InvaderAssassin", "ivea", _R((1054, "InvaderGenericHelm"), (1046, "InvaderBodyAll"),
                                             (1065, "InvaderAssassinWeapon"), (1065, "InvaderAssassinWeapon")),
         ((_F1, ()),)),
        (1185, "InvaderBarbarian", "iveb", _R((1066, "InvaderBarbarianHelm"), (1048, "InvaderBodyMedHeavy")),
         ((_crt(3, 0), _R((1077, "InvaderBarbarian2h"))),
          (_crt(3, 1), _R((1067, "InvaderBarbarianThrow"), (1067, "InvaderBarbarianThrow"))),
          (_crt(3, 2), _R((1071, "InvaderBarbarian1h"), (1071, "InvaderBarbarian1h"))))),
        (1186, "InvaderDruid", "ived", _R((1078, "InvaderDruidHelm"), (1046, "InvaderBodyAll"),
                                          (1079, "InvaderDruidWeapon"), (1055, "InvaderGenericShield")), ((_F1, ()),)),
        (1187, "InvaderNecromancer", "iven", _R((1054, "InvaderGenericHelm"), (1047, "InvaderBodyLightMed"),
                                                (1080, "InvaderNecroWeapon"), (1081, "InvaderNecroShield")), ((_F1, ()),)),
        (1188, "InvaderPaladin", "ivep", _R((1054, "InvaderGenericHelm"), (1048, "InvaderBodyMedHeavy"),
                                            (1085, "InvaderPaladinWeapon"), (1086, "InvaderPaladinShield")), ((_F1, ()),)),
        (1189, "InvaderSorceress", "ives", _R((1062, "InvaderCirclets"), (1047, "InvaderBodyLightMed")),
         ((_crt(2, 1), _R((1083, "InvaderSorc1hWeapon"), (1055, "InvaderGenericShield"))),
          (_crt(2, 0), _R((1082, "InvaderSorc2hWeapon")))))):
    DEATH_SCRIPTS[_c] = _ds(_id, "103782C0", "the invasion event (0x14): its ear and one item from each of its "
                            "Invader treasure classes (killer's MF, its level)", *_inv(_ear, _rows, _br))
# Each death script in a player's words (D1396.1): what it drops, how many, where, chances as 1 in N, with the
# brain entry it was read in. The page shows these; the code words above (`does`, the handler) go behind its
# "source" link. A script that drops nothing has none and is not shown (D860.5).
_UBER, _MAPEV = "uber-boss-death-drops", "map-and-event-boss-death-drops"
_SOUL = "In Hell it also drops an Uber Soul, 1 time in {n}."
_TRIST_PLAIN = "The last of the three Uber Tristram bosses to die also drops a Hellfire Torch base and an Uber Horn."
_INV_PLAIN = ("In the invasion event it drops its ear and one item from each of its Invader treasure classes, at its "
              "own level and with your magic find.")
_DJINN_PLAIN = (f"It also drops {DJINN_DELAYED_ITEMS} more items of its own treasure class over the next seconds, "
                f"{DELAYED_PER_CALL} at a time, with 0 magic find, in every difficulty.")
_SHADOW_PLAIN = ("In the Shadows event it drops a Pandemonium Key {k}, more often the smaller its pack is (this row's "
                 "chance counts it); the event ends at the sixth key.")
DEATH_PLAIN = {
    242: (_SOUL.format(n=56), _UBER), 243: (_SOUL.format(n=21), _UBER), 544: (_SOUL.format(n=13), _UBER),
    704: (_TRIST_PLAIN, _UBER), 705: (_TRIST_PLAIN, _UBER), 709: (_TRIST_PLAIN, _UBER),
    706: ("It always drops Mephisto's Brain.", _UBER), 707: ("It always drops Diablo's Horn.", _UBER),
    708: ("It always drops Baal's Eye.", _UBER),
    789: ("It always drops an Annihilus base; with an uber difficulty of 1 or more it also drops one of five uber "
          "uniques 1 time in 200.", _UBER),
    881: ("PD2's own per-kill rolls and map rules do not apply to it.", "death-script-switch"),
    1095: ("PD2's own per-kill rolls and map rules do not apply to it.", "death-script-switch"),
    919: ("In the Summoner map event, its first kill drops maps (Tier 1 to 3, mostly of the map's own tier), a unique "
          "map 1 time in 10, and opens a portal.", _MAPEV),
    922: (f"It drops a Splinter and 20 to 24 more items of ShadowOfMendeln over the next seconds, {DELAYED_PER_CALL} at "
          "a time, with 0 magic find.", "shadow-rathma-map-boss-waves"),
    935: ("The second clone to die drops a Corrupted Worldstone Shard; an unlimited Horadric book or a Skeleton Key "
          "1 time in 50 (44 at uber difficulty 1, 38 at 2); and with an uber difficulty of 1 or more one of three "
          "Rathma uniques 1 time in 200.", _UBER),
    945: ("It drops its own treasure class 9 more times: one each time a hit takes 10% of its life, the rest when it "
          "dies.", "fallen-ai-treasure-fallen"),
    989: ("The last Uber Ancient to die drops 44 to 65 items of UberAncients, 3 at a time, with 0 magic find, and "
          "three Standards of Heroes.", "uber-ancients-reward"),
    993: (_SHADOW_PLAIN.format(k=2), "shadows-event-keys"),
    994: (_SHADOW_PLAIN.format(k=1), "shadows-event-keys"),
    995: (_SHADOW_PLAIN.format(k=3), "shadows-event-keys"),
    1058: ("In his map he drops a magic Grand Charm (item level 99) with a random affix from his list.", _MAPEV),
    1061: ("In Zhar's map it drops a magic Grand Charm (item level 90) 1 time in 2.", _MAPEV),
    1060: ("In his map (the Hellcaves) he drops 2 or 3 random uniques, item level 99, unidentified: any unique of "
           "level 1 to 99 that can drop.", "warlord-of-blood-uniques-in-map-event-31"),
    1174: ("In its map it drops 3 random uniques, item level 99, unidentified, of bases that take sockets, with 1-2 "
           "sockets (2-4 on a two-handed base).", "ureh-boss-socketed-uniques"),
    1094: ("In its map it drops a Rainbow Facet (any of the eight, 1 in 8 each).", _MAPEV),
    1112: ("With an uber difficulty of 1 or more it drops a Demonic Cube: 1 time in 75 at 1, 1 time in 50 at 2.",
           _UBER),
    1148: ("In its map it drops a Puzzlepiece and opens a portal.", _MAPEV),
    1166: ("In its map it drops a Puzzlebox.", _MAPEV),
    1194: ("It drops 3 random uniques, each any unique of level 1 to 99 that can drop, always ethereal on a weapon "
           "or armour base with durability.", "death-script-random-unique-pick"),
    1195: (_DJINN_PLAIN, "djinn-kulle-delayed-drops"),
}
for _c, _from in ((990, 989), (991, 989), (936, 935), (1062, 1061), (1063, 1061), (1196, 1195), (1241, 1195)):
    DEATH_PLAIN[_c] = DEATH_PLAIN[_from]
for _c in range(1183, 1190):
    DEATH_PLAIN[_c] = (_INV_PLAIN, _MAPEV)
for _c, _s in DEATH_SCRIPTS.items():
    _s["plain"], _s["rule"] = DEATH_PLAIN.get(_c, ("", "death-scripts-without-items"))
# The highest uber_difficulty the tools take (D614.1): S14's cube steps a dcma, rtma or luca 0 -> 1 -> 2 -> 0
# (CubeMain.txt, op 18 on stat 185; test_gamedata_drops checks it against the tables), so 2 is the most an
# unedited item has. The game code takes any u (5 save bits), but Lucion's fight divides by 3 - u (D557.1,
# brain entry lucion-fight-divides-by-zero-at-uber-difficulty-3): 3 is refused, with this said.
UBER_DIFFICULTY_MAX = 2
UBER_DIFFICULTY_REFUSED = (f"uber_difficulty must be a whole number from 0 to {UBER_DIFFICULTY_MAX}: S14's cube "
                           f"steps the item 0, 1, 2, then back to 0; 3 is only on an edited item, and Lucion's "
                           f"fight divides by zero at 3")

MAX_NODES = 60000      # runtime guard: treasure class evaluations per call
MAX_PATH_VISITS = 4000


# ----------------------------------------------------------------------------------------------
# table data, built once per Tables


class _TC:
    __slots__ = ("name", "idx", "group", "level", "picks", "ratios", "nodrop", "entries")

    def __init__(self, name, idx, group, level, picks, ratios, nodrop):
        self.name, self.idx, self.group, self.level = name, idx, group, level
        self.picks, self.ratios, self.nodrop = picks, ratios, nodrop
        self.entries: list = []   # (prob, ("tc", name) | ("item", code, forced))


class _Data:
    def __init__(self, t: Tables):
        self.t = t
        self.items: dict[str, dict] = {}
        self.item_order: list[str] = []
        for fname in ("Weapons.txt", "Armor.txt", "Misc.txt"):   # Items.txt order of the game
            for r in t.extra(fname):
                code = r.get("code", "").strip()
                if not code or code in self.items:
                    continue
                self.items[code] = {
                    "level": num(r.get("level", "")), "spawnable": num(r.get("spawnable", "")) > 0,
                    "quest": num(r.get("quest", "")) > 0, "unique": num(r.get("unique", "")) > 0,
                    "uber": r.get("ubercode", "").strip(), "ultra": r.get("ultracode", "").strip(),
                    "type": r.get("type", "").strip(), "type2": r.get("type2", "").strip(),
                    "gemsockets": num(r.get("gemsockets", "")),
                }
                self.item_order.append(code)
        self.auto_types = {c for c, r in t.type_row.items() if num(r.get("TreasureClass", "")) > 0}
        self.normal_types = self._kinds_of(MAP_QUALITY_TYPE)
        self._auto_lists: dict[str, list] = {}

        # Unique / set rows numbered as the game numbers them (DECISIONS 29: every row but the
        # "Expansion" divider; t.uniques / t.sets already are).
        self.unique_rows = t.uniques
        self.set_rows = t.sets
        self.unique_by_index = {}
        for i, r in enumerate(self.unique_rows):
            self.unique_by_index.setdefault(r.get("index", "").strip(), i)
        self.set_by_index = {}
        for i, r in enumerate(self.set_rows):
            self.set_by_index.setdefault(r.get("index", "").strip(), i)
        sets = [r for r in t.extra("Sets.txt") if r.get("index", "").strip() != "Expansion"]
        self.set_id = {r.get("index", "").strip(): i for i, r in enumerate(sets)}

        self.ratios = t.extra("ItemRatio.txt")
        self.monstats = t.extra("MonStats.txt")
        self.superuniques = [r for r in t.extra("SuperUniques.txt") if r.get("Superunique", "").strip()]
        self.levels = t.extra("Levels.txt")
        self.level_by_id = {num(r.get("Id", "")): r for r in self.levels if r.get("Id", "").strip()}
        self.su_areas = {k.lower(): v for k, v in SU_AREAS.items()}
        self.mon_by_id = {}
        for r in self.monstats:
            self.mon_by_id.setdefault(r.get("Id", "").strip().lower(), r)
        # The game's class id: the row number without the "Expansion" divider (not MonStats hcIdx, D1253.2).
        self.mon_rows = t.monster_rows()
        self.mon_class = {id(r): i for i, r in enumerate(self.mon_rows)}
        self.stats = {num(r.get("ID", ""), -1): r for r in t.extra("ItemStatCost.txt") if r.get("Stat", "").strip()}
        self.stat_by_norm = {norm(r["Stat"]): i for i, r in self.stats.items()}

        # Treasure classes: the automatic ones are registered first, then TreasureClassEx rows in
        # order; an entry can only name a class already registered (the linker grows row by row).
        self.tcs: dict[str, _TC] = {}
        self.tc_order: list[_TC] = []
        self.tc_lower: dict[str, str] = {}
        for r in t.extra("TreasureClassEx.txt"):
            name = r.get("Treasure Class", "")
            if not name:
                break   # the game stops at the first row without a name
            picks = num(r.get("Picks", ""))
            tc = _TC(name, len(self.tc_order), num(r.get("group", "")), num(r.get("level", "")),
                     picks if picks else 1,
                     (num(r.get("Unique", "")), num(r.get("Set", "")), num(r.get("Rare", "")),
                      num(r.get("Magic", ""))), num(r.get("NoDrop", "")))
            if name not in self.tcs:
                self.tcs[name] = tc
                self.tc_lower.setdefault(name.lower(), name)
            self.tc_order.append(tc)
            for n in range(1, 11):
                raw = r.get(f"Item{n}", "")
                if not raw:
                    break
                prob = num(r.get(f"Prob{n}", ""))
                if prob <= 0:
                    continue
                ent = self._entry(raw)
                if ent is not None:
                    tc.entries.append((prob, ent))

    def _kinds_of(self, row: tuple[int, str]) -> set[str]:
        """The ItemTypes codes that are ItemTypes row `row` = (number, expected code) or one of its kinds (Equiv1/2
        followed up), empty when that row is not the expected code in these tables."""
        rows = [r for r in self.t.extra("ItemTypes.txt") if r.get("ItemType", "").strip() != "Expansion"]
        idx, code = row
        if not (0 <= idx < len(rows)) or rows[idx].get("Code", "").strip() != code:
            return set()
        out = set()
        for ty in self.t.type_equiv:
            todo, seen = [ty], set()
            while todo:
                x = todo.pop()
                if x == code:
                    out.add(ty)
                    break
                if x in seen:
                    continue
                seen.add(x)
                todo.extend(self.t.type_equiv.get(x, ()))
        return out

    def _entry(self, raw: str):
        s = raw.replace('"', "")
        name = s.split(",", 1)[0]
        if len(name) <= 4 and name in self.items:
            return ("item", name, None)
        if name in self.tcs or self._auto_name(name):
            return ("tc", name)
        u = self.unique_by_index.get(name)
        if u is not None and u > 0:          # FOG_GetRowFromTxt(...) > 0: row 0 cannot be named
            code = self.unique_rows[u].get("code", "").strip()
            if code in self.items:
                return ("item", code, ("u", u))
        st = self.set_by_index.get(name)
        if st is not None:
            code = self.set_rows[st].get("item", "").strip()
            if code in self.items:
                return ("item", code, ("s", st))
        return None   # the game drops an entry it cannot parse

    # automatic "<type><level>" classes ------------------------------------------------------
    def _auto_name(self, name: str):
        m = re.match(r"^(.*?)(\d+)$", name)
        if not m or m.group(1) not in self.auto_types:
            return None
        lvl = int(m.group(2))
        if lvl < AUTO_STEP or lvl > AUTO_MAX or lvl % AUTO_STEP:
            return None
        return m.group(1), lvl

    def tc(self, name: str) -> _TC | None:
        tc = self.tcs.get(name)
        if tc is not None:
            return tc
        auto = self._auto_name(name)
        if auto is None:
            return None
        ty, lvl = auto
        lst = self._auto_lists.get(ty)
        if lst is None:
            lst = []
            for code in self.item_order:
                it = self.items[code]
                if it["quest"] or not it["spawnable"] or not self.t.is_type(code, ty):
                    continue
                if ty != MISSILE_POTION and self.t.is_type(code, MISSILE_POTION):
                    continue
                rarity = num(self.t.type_row.get(it["type"], {}).get("Rarity", ""))
                lst.append((it["level"], code, max(rarity, 1)))
            self._auto_lists[ty] = lst
        tc = _TC(name, -1, 0, lvl - AUTO_STEP, 1, (0, 0, 0, 0), 0)
        tc.entries = [(p, ("item", code, None)) for (ilvl, code, p) in lst if lvl - AUTO_STEP < ilvl <= lvl]
        self.tcs[name] = tc
        return tc

    def upgrade(self, tc: _TC, mlvl: int) -> _TC:
        """DATATBLS_GetTreasureClassExRecordFromIdAndLevel: walk on to the following rows of the
        same group while their level is at most the monster level."""
        if tc.idx < 0 or not tc.group or mlvl <= 0:
            return tc
        i = tc.idx
        while i + 1 < len(self.tc_order) and self.tc_order[i + 1].group == tc.group \
                and self.tc_order[i + 1].level <= mlvl:
            i += 1
        return self.tc_order[i]

    def can_upgrade(self, tc: _TC) -> bool:
        return tc.idx >= 0 and bool(tc.group) and tc.idx + 1 < len(self.tc_order) \
            and self.tc_order[tc.idx + 1].group == tc.group

    def ratio_row(self, code: str) -> tuple[dict, str]:
        """DATATBLS_GetItemRatioTxtRecord: rows whose "Class Specific" and "Uber" match the item, the
        last one of the highest Version <= 100."""
        it = self.items[code]
        trow = self.t.type_row.get(it["type"], {})
        cls = 1 if trow.get("Class", "").strip() else 0
        uber = 0
        if (self.t.is_type(code, "armo") or self.t.is_type(code, "weap")) \
                and code in (it["uber"], it["ultra"]) and it["type"] != MISSILE_POTION and not it["quest"]:
            uber = 1
        best, last = None, -1
        for r in self.ratios:
            v = num(r.get("Version", ""))
            if num(r.get("Class Specific", "")) == cls and num(r.get("Uber", "")) == uber \
                    and v <= RATIO_VERSION and v >= last:
                best, last = r, v
        if best is None:
            raise ValueError(f"ItemRatio.txt has no row for {code}")
        return best, f"{best.get('Function', '').strip()} (Version {last}, Uber {uber}, Class Specific {cls})"


# Which class a kill drops (the treasure class explorer reads these too, D1110.2) -----------------------
KIND_COLUMN = {"normal": 1, "champion": 2, "berserk": 2, "unique": 3, "quest": 4}   # berserk: a champion


def class_name(d: _Data, src_kind: str, src: dict, diff: int, kind: str = "normal") -> str:
    """MONSTERMODE_DropTreasure: a monster's TreasureClass1-4 (normal, champion, unique, quest) of the
    difficulty; a super unique's own TC(N/H), else its class's TreasureClass3. "" when it has none."""
    sfx = DIFF_SUFFIX[diff]
    if src_kind == "superunique":
        name = src.get("TC" + sfx, "").strip()
        mon = d.mon_by_id.get(src.get("Class", "").strip().lower())
        if not name and mon is not None:   # MONSTERMODE_DropTreasure falls back to TreasureClass3
            name = mon.get("TreasureClass3" + sfx, "").strip()
        return name
    return src.get(f"TreasureClass{KIND_COLUMN[kind]}{sfx}", "").strip()


def no_upgrade(mon: dict | None) -> bool:
    """MonStats boss or noRatio: the monster's class never moves up by level (ITEMS_DropTreasureClassById)."""
    return bool(mon is not None and (num(mon.get("boss", "")) or num(mon.get("noRatio", ""))))


def moves_up(d: _Data, tc: _TC | None, diff: int, boss: bool) -> bool:
    """ITEMS_DropTreasureClassById: in Nightmare and Hell a kill's class moves up its group by monster level
    (`_Data.upgrade`), unless the monster is a boss or noRatio (`no_upgrade`)."""
    return tc is not None and diff > 0 and not boss and d.can_upgrade(tc)


def ratio_factor(value: int) -> Fraction | None:
    """How much likelier a treasure class's Unique/Set/Rare/Magic ratio `value` makes that quality's roll
    (`_Calc.quality`: the roll's number c becomes c - c * value / 1024, the chance 128 / c): 1024 / (1024 - value),
    before the roll's integer steps and its cap at a certain roll; None at 1024 or more (always that quality, as
    far as this step goes)."""
    if value >= 1024:
        return None
    return Fraction(1024, 1024 - max(value, 0))


_CACHE: dict[int, tuple[Tables, _Data]] = {}


def _data(t: Tables) -> _Data:
    t = shared_base(t)   # D983.1: a shared set's drop data is its base's, built on the base
    hit = _CACHE.get(id(t))
    if hit is not None and hit[0] is t:
        return hit[1]
    if not t.extra("TreasureClassEx.txt"):
        raise ValueError("this build's tables have no TreasureClassEx.txt")
    d = _Data(t)
    if len(_CACHE) >= 4:
        _CACHE.clear()
    _CACHE[id(t)] = (t, d)
    return d


# ----------------------------------------------------------------------------------------------
# small helpers


def _cdiv(a: int, b: int) -> int:
    """C integer division (truncates toward zero)."""
    if b == 0:
        raise ValueError("ItemRatio.txt has a zero divisor")
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


_FMT_MAX = 4096
_fmt_memo: dict = {}


def _fmt(p: Fraction) -> dict:
    """A chance as the tool gives it; a ranking gives the same few chances thousands of times, so each is
    worked out once (a copy is returned, D893.3)."""
    out = _fmt_memo.get(p)
    if out is None:
        if len(_fmt_memo) >= _FMT_MAX:
            _fmt_memo.clear()
        out = _fmt_memo[p] = _fmt_new(p)
    return dict(out)


def _fmt_new(p: Fraction) -> dict:
    out = {"probability": float(f"{float(p):.4g}")}
    if p > 0:
        n = 1 / p
        out["one_in"] = round(float(n), 1) if n < 1000 else int(round(float(n)))
    else:
        out["one_in"] = None
    s = f"{p.numerator}/{p.denominator}"
    if len(s) <= 30:
        out["fraction"] = s
    return out


def _f(p: Fraction) -> float:
    return float(f"{float(p):.4g}")


def _item_name(t: Tables, code: str) -> str:
    return clean(t.item_name(code)).strip()


def _nodrop(nodrop: int, total: int, players: int) -> int:
    """D2GAME_DropTC_6FC51360: with n > 1 players, r = (NoDrop / (total + NoDrop)) ** n and the
    NoDrop used is int(total / (1 - r) * r) (computed in doubles by the game, exactly here)."""
    if not nodrop or players <= 1:
        return nodrop
    r = Fraction(nodrop, total + nodrop) ** players
    if r == 1:
        return 0
    return int(total * r / (1 - r))

def nodrop_count(players: int, party: int = 1) -> int:
    """The players NoDrop counts (D2GAME_DropTC_6FC51360, brain treasure-class-drop-unpatched): the killer's party
    plus half the other players, rounded down; /players 8 alone counts 4."""
    return min(party + (players - party) // 2, players)



# ----------------------------------------------------------------------------------------------
# the calculation


class _Target:
    def __init__(self, kind, code=None, row=None, name="", tc=None, dropped=False):
        self.kind, self.code, self.row, self.name, self.tc = kind, code, row, name, tc
        # dropped: a unique target whose row already dropped in the game (drop_chance's `dropped`, D1040.2): a
        # unique roll that picks it fails and the item becomes rare (unique-roll-already-dropped-row-becomes-rare)
        self.dropped = dropped


def limited(d: "_Data", code: str, row: int) -> bool:
    """Whether a unique roll of base `code` that picks UniqueItems `row` can fail as already dropped: not for a
    quest base (Items +0x12A, D2Game 6FC2F658) nor for a row with the nolimit column (6FC2EE19, D1031.1)."""
    it = d.items.get(code) or {}
    return not it.get("quest") and not num(d.unique_rows[row].get("nolimit", ""))


def dropped_share(pool, dropped) -> Fraction:
    """The share of a unique roll's pick that lands on an already-dropped row: their weights over all candidates'
    (each candidate keeps its weight in the pick, D2Game 6FC2F62A; with all at 0 the last one is taken)."""
    rows = dict(pool)
    total = sum(rows.values())
    if total:
        return Fraction(sum(w for i, w in rows.items() if i in dropped), total)
    return Fraction(1 if pool and pool[-1][0] in dropped else 0)


_CALC_MEMOS_MAX = 256


class Source:
    """A source as _resolve_source gives it: kind "monster" (a MonStats row), "superunique" (a SuperUniques row)
    or "tc" (row = the treasure class name). For callers that walk the tables' own rows (D854.1)."""
    __slots__ = ("kind", "row")

    def __init__(self, kind: str, row):
        if kind not in ("monster", "superunique", "tc"):
            raise ValueError(f"no source kind {kind!r}")
        self.kind, self.row = kind, row


class _Calc:
    prune = True   # walk a subtree with no hit by its item counts alone (D1009.1); False walks it all (tests)

    def __init__(self, d: _Data, target: _Target, ilvl, mf: int, players: int, hellbovine: bool):
        self.d, self.target, self.ilvl, self.mf = d, target, ilvl, mf
        self.players, self.hellbovine = players, hellbovine
        self.nodes = 0
        # The memos hold results that depend only on these arguments and the tree, never on self.cap or the
        # call that made them, so every _Calc with the same arguments shares them (a ranking asks the same
        # classes for hundreds of monsters, D854.1). Bounded per _Data.
        # A base or a treasure class is a hit by its code or name alone: item level, MF and the Hellbovine only
        # reach the quality and the unique and set pools, which only a unique or set target asks while walking
        # the tree (`hit`), so their tree memos are shared over those (D893.2). The quality memo keeps them.
        shared = d.__dict__.setdefault("_calc_memos", {})
        quality_key = (target.kind, target.code, target.row, target.name, target.tc, ilvl, mf, players, hellbovine,
                       target.dropped)
        key = quality_key if target.kind in ("unique", "set") else \
            (target.kind, target.code, target.row, target.name, target.tc, players)
        memos = shared.get(key)
        if memos is None:
            if len(shared) >= _CALC_MEMOS_MAX:
                shared.clear()
            memos = shared[key] = ({}, {}, {}, {})
        self._miss, self._triple, self._contains, self._lacks_memo = memos
        # The most items a class can drop is the tree's alone: one memo for every target (D976.4).
        self._max = d.__dict__.setdefault("_max_memos", {})
        # What does not depend on the target at all (D976.4): a class's shares by the players, and the (no item,
        # an item) pair of a subtree that holds no hit. Keyed by the class object, which lives as long as `d`.
        self._shares = d.__dict__.setdefault("_share_memos", {})
        self._blank = d.__dict__.setdefault("_blank_memos", {})
        self._reach = d.__dict__.setdefault("_reach_memos", {})
        self._counts = d.__dict__.setdefault("_count_memos", {})
        quality = d.__dict__.setdefault("_quality_memos", {})
        self._quality = quality.get(quality_key)
        if self._quality is None:
            if len(quality) >= _CALC_MEMOS_MAX:
                quality.clear()
            self._quality = quality[quality_key] = {}
        self.quality_used = target.kind in ("unique", "set")
        self.cap = MAX_ITEMS   # the drop's item stop: 6 for a kill, 3 per delayed-drop call (D303.1)

    # --- quality --------------------------------------------------------------------------
    def quality(self, code: str, ctx: tuple) -> dict:
        """Chances of each quality for base `code` dropped with the inherited treasure class
        ratios ctx = (unique, set, rare, magic), at item level self.ilvl (D2GAME_DropTC_6FC51360)."""
        key = (code, ctx)
        if key in self._quality:
            return self._quality[key]
        t, it = self.d.t, self.d.items[code]
        trow = t.type_row.get(it["type"], {})
        q = {"unique": Fraction(0), "set": Fraction(0), "rare": Fraction(0), "magic": Fraction(0),
             "superior": Fraction(0), "normal": Fraction(0), "low": Fraction(0)}
        if num(trow.get("Normal", "")):
            q["normal"] = Fraction(1)
            q["note"] = "this type always drops normal (ItemTypes Normal)"
        elif it["type"] in self.d.normal_types:
            q["normal"] = Fraction(1)
            q["note"] = "PD2 makes a map dropped by a treasure class normal (ProjectDiablo.dll 103721F0)"
        elif it["unique"] or (num(trow.get("Magic", "")) and it["quest"]):
            q["unique"] = Fraction(1)
            q["note"] = "this base always drops unique"
        else:
            row, label = self.d.ratio_row(code)
            q["itemratio"] = label
            ld = self.ilvl - it["level"]
            md = self.mf + 100

            def plain(col):
                # superior and normal (6FC2FF46 - 6FC2FFB5): (column - ld / divisor) << 7, no MF, no class ratio
                # and no Min: certain at 0 or less, else 128 in it (D1507.2)
                c = (num(row.get(col, "")) - _cdiv(ld, num(row.get(col + "Divisor", "")))) * 128
                return Fraction(1) if c <= 0 else min(Fraction(1), Fraction(128, c))

            def chance(col, tc_val, mf_div):
                k = num(row.get(col, "")) - _cdiv(ld, num(row.get(col + "Divisor", "")))
                base = k * 128   # "<< 7"
                if self.mf != 0 and mf_div:
                    base = _cdiv(12800 * k, mf_div)
                base = max(base, num(row.get(col + "Min", "")))
                c = base - _cdiv(base * tc_val, 1024)
                return Fraction(1) if c <= 0 else min(Fraction(1), Fraction(128, c))

            if self.mf <= -100:
                # 6FC2FD30: MF -100 or less jumps from the start straight to the superior roll
                q["note"] = "magic find of -100 or less: no magic items"
                after = Fraction(1)
            else:
                # effective magic find divisors (D2GAME_DropTC_6FC51360): unique 250, set 500, rare 600
                # diminishing returns once MF > 10; magic uses MF + 100 directly.
                u_div = 50 * (5 * md - 500) // (md + 150) + 100 if md > 110 else md
                s_div = 100 * (5 * md - 500) // (md + 400) + 100 if md > 110 else md
                r_div = 200 * (3 * md - 300) // (md + 500) + 100 if md > 110 else md
                pu = chance("Unique", ctx[0], u_div)
                ps = chance("Set", ctx[1], s_div)
                rest = (1 - pu) * (1 - ps)
                pr = chance("Rare", ctx[2], r_div) if num(trow.get("Rare", "")) else Fraction(0)
                pm = Fraction(1) if num(trow.get("Magic", "")) else chance("Magic", ctx[3], md)
                q["unique"], q["set"] = pu, (1 - pu) * ps
                q["rare"] = rest * pr
                q["magic"] = rest * (1 - pr) * pm
                after = rest * (1 - pr) * (1 - pm)
            ph, pn = plain("HiQuality"), plain("Normal")
            q["superior"] = after * ph
            q["normal"] = after * (1 - ph) * pn
            q["low"] = after * (1 - ph) * (1 - pn)
        self._quality[key] = q
        return q

    def unique_pool(self, code: str):
        """Candidates with their weights. PD2 (ProjectDiablo.dll patch at D2Game 6FC2F5CE) weighs a row by
        its rarity as it is: rarity 0 weighs 0 (vanilla 1.13c makes it 1)."""
        by_code = self.d.__dict__.get("_unique_by_code")
        if by_code is None:   # the rows of each base that can roll at all, read once per table set (D976.5)
            by_code = self.d.__dict__["_unique_by_code"] = {}
            for i, r in enumerate(self.d.unique_rows):
                if num(r.get("enabled", "")) == 1 and not num(r.get("ladder", "")):
                    by_code.setdefault(r.get("code", "").strip(), []).append(
                        (i, num(r.get("lvl", "")), max(num(r.get("rarity", "")), 0)))
        return [(i, w) for i, lvl, w in by_code.get(code, ()) if lvl <= self.ilvl]

    def set_pool(self, code: str):
        by_code = self.d.__dict__.get("_set_by_code")
        if by_code is None:   # likewise (D976.5)
            by_code = self.d.__dict__["_set_by_code"] = {}
            for i, r in enumerate(self.d.set_rows):
                by_code.setdefault(r.get("item", "").strip(), []).append(
                    (i, num(r.get("lvl", "")), self.d.set_id.get(r.get("set", "").strip()) == COW_SET_ID,
                     num(r.get("rarity", "")) or 1))
        return [(i, w) for i, lvl, cow, w in by_code.get(code, ())
                if lvl <= self.ilvl and not (cow and not self.hellbovine)]

    @staticmethod
    def _share(pool, row, forced=None):
        rows = dict(pool)
        if forced is not None and forced in rows:
            return Fraction(1 if forced == row else 0)
        total = sum(rows.values())
        if total:
            return Fraction(rows.get(row, 0), total)
        # Every candidate weighs 0: the game rolls 0 of 0 and its walk over the running totals
        # (D2Game 6FC2F63A) ends on the last candidate.
        return Fraction(1 if pool and pool[-1][0] == row else 0)

    def hit(self, code: str, forced, ctx, mode) -> Fraction:
        tg = self.target
        if mode == "any":
            return Fraction(1)
        if tg.kind == "base":
            return Fraction(1 if code == tg.code else 0)
        if tg.kind == "tc" or code != tg.code:
            return Fraction(0)
        if tg.kind == "unique":
            if forced is not None:
                # PD2's unique roll (ProjectDiablo 103856D0, entry named-unique-row-made-directly) makes a
                # named UniqueItems row directly: no enabled, ladder, level or already-dropped test.
                return Fraction(1 if forced[0] == "u" and forced[1] == tg.row else 0)
            if tg.dropped:
                return Fraction(0)   # the roll picks the row and fails: the item is rare (D1031.1)
            return self.quality(code, ctx)["unique"] * self._share(self.unique_pool(code), tg.row)
        if forced is not None:
            # PD2's set roll (ProjectDiablo 10385670) makes a named SetItems row directly: no level test and
            # no Cow King set test (entry named-set-row-made-directly, D731.1).
            return Fraction(1 if forced == ("s", tg.row) else 0)
        return self.quality(code, ctx)["set"] * self._share(self.set_pool(code), tg.row)

    # --- tree helpers ----------------------------------------------------------------------
    def _tick(self, depth):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ValueError("this treasure class tree is too large to compute")
        if depth > MAX_DEPTH:
            raise ValueError("treasure classes nest deeper than the game allows")

    def sub(self, name: str) -> _TC:
        tc = self.d.tc(name)
        if tc is None:
            raise ValueError(f"treasure class {name!r} is missing")
        return tc

    @staticmethod
    def merge(ctx, tc):
        return tuple(map(max, ctx, tc.ratios))

    def ckey(self, ctx):
        return ctx if self.quality_used else None

    @staticmethod
    def seq(tc: _TC):
        """Negative picks: the entries picked in order, r = 0 .. -picks-1 against the running
        totals, stopping once r reaches the total."""
        out, cum, i = [], 0, 0
        ents = tc.entries
        total = sum(p for p, _ in ents)
        for r in range(-tc.picks):
            if r >= total:
                break
            while cum + ents[i][0] <= r:
                cum += ents[i][0]
                i += 1
            out.append(ents[i][1])
        return out

    def max_items(self, tc: _TC, stack=()) -> int:
        if tc.name in self._max:
            return self._max[tc.name]
        if tc.name in stack:
            raise ValueError(f"treasure class {tc.name!r} contains itself")
        if len(stack) > MAX_DEPTH:
            raise ValueError("treasure classes nest deeper than the game allows")
        st = stack + (tc.name,)

        def one(ent):
            return self.max_items(self.sub(ent[1]), st) if ent[0] == "tc" else 1
        if not tc.entries:
            m = 0
        elif tc.picks > 0:
            m = tc.picks * max(one(e) for _, e in tc.entries)
        else:
            m = sum(one(e) for e in self.seq(tc))
        self._max[tc.name] = m
        return m

    def pick_shares(self, tc: _TC):
        """(share of NoDrop, [(share, entry)]) for one positive pick, NoDrop adjusted for players."""
        key = (id(tc), self.players)
        got = self._shares.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        total = sum(p for p, _ in tc.entries)
        nd = _nodrop(tc.nodrop, total, self.players)
        den = total + nd
        res = Fraction(nd, den), [(Fraction(p, den), e) for p, e in tc.entries]
        self._shares[key] = (tc, res)
        return res

    # --- subtrees that hold no hit (D976.4) -----------------------------------------------------
    def lacks(self, tc: _TC, stack=()) -> bool:
        """True when no entry under `tc` can be a hit in "hit" mode and walking it cannot fail: every class it
        names exists, none repeats on the way down, every positive pick has shares. False when unsure.
        Read from the class's reach (`reach`, D1009.1), which is the same for every target."""
        key = id(tc)
        got = self._lacks_memo.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        ok, codes, names, _ = self.reach(tc)
        tg = self.target
        res = ok and (tg.tc not in names if tg.kind == "tc" else tg.code not in codes)
        self._lacks_memo[key] = (tc, res)
        return res

    def reach(self, tc: _TC, stack=()) -> tuple:
        """(walk ok, base codes under `tc`, class names under it and its own, cut by depth) for the players: walk ok
        when every class it names exists, none repeats on the way down, it nests at most MAX_DEPTH deep and every
        positive pick has shares. The same for every target, so kept per table set (D1009.1)."""
        key = (id(tc), self.players)
        got = self._reach.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        if tc.name in stack:   # a repeat: tc and every class on the way back to it lie on a loop
            return False, frozenset(), frozenset(), False
        if len(stack) > MAX_DEPTH:
            return False, frozenset(), frozenset(), True
        ok, cut = True, False
        try:
            if tc.picks > 0 and tc.entries:
                self.pick_shares(tc)
        except (ArithmeticError, ValueError):
            ok = False
        codes, names = set(), {tc.name}
        st = stack + (tc.name,)
        for _, e in tc.entries if ok else ():
            if e[0] == "tc":
                sub = self.d.tc(e[1])
                if sub is None:
                    ok = False
                    break
                sok, scodes, snames, scut = self.reach(sub, st)
                cut = cut or scut
                if not sok:
                    ok = False
                    break
                codes |= scodes
                names |= snames
            else:
                codes.add(e[1])
        res = (ok, frozenset(codes), frozenset(names), cut)
        if not cut or not stack:   # a cut by depth holds only for this stack
            self._reach[key] = (tc, res)
        return res

    def blank(self, tc: _TC) -> tuple:
        """(no item, an item) for one run of a class that drops at most one item and holds no hit: `triple`'s
        first two parts, the same for every target."""
        key = (id(tc), self.players)
        got = self._blank.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        if not tc.entries:
            res = (Fraction(1), Fraction(0))
        elif tc.picks > 0:
            nd, shares = self.pick_shares(tc)
            a, b = nd, Fraction(0)
            for s, e in shares:
                ea, eb = self.blank(self.sub(e[1])) if e[0] == "tc" else (Fraction(0), Fraction(1))
                a, b = a + s * ea, b + s * eb
            res = (a, b)
        else:
            sq = self.seq(tc)
            e = sq[0] if sq else None
            res = (Fraction(1), Fraction(0)) if e is None else \
                self.blank(self.sub(e[1])) if e[0] == "tc" else (Fraction(0), Fraction(1))
        self._blank[key] = (tc, res)
        return res

    # --- per kill without the 6-item cap -----------------------------------------------------
    def miss(self, tc: _TC, ctx, mode, depth=0) -> Fraction:
        """Chance that running `tc` (all its picks) drops no hit."""
        if self.target.kind == "tc" and tc.name == self.target.tc:
            mode = "any"
        key = (tc.name, self.ckey(ctx), mode)
        if key in self._miss:
            return self._miss[key]
        self._tick(depth)
        if not tc.entries or (mode == "hit" and self.lacks(tc)):
            m = Fraction(1)
        elif tc.picks > 0:
            nd, shares = self.pick_shares(tc)
            if mode == "hit" and self.prune:
                # an entry with no hit under it misses for sure: its share adds to NoDrop's (D1009.1)
                blank, shares = self.split_miss(tc, nd, shares)
                per = blank + sum(s * self.ent_miss(e, ctx, mode, depth) for s, e in shares)
            else:
                per = nd + sum(s * self.ent_miss(e, ctx, mode, depth) for s, e in shares)
            m = per ** tc.picks
        else:
            m = Fraction(1)
            for e in self.seq(tc):
                m *= self.ent_miss(e, ctx, mode, depth)
        self._miss[key] = m
        return m

    def ent_miss(self, e, ctx, mode, depth):
        if e[0] == "tc":
            sub = self.sub(e[1])
            return self.miss(sub, self.merge(ctx, sub), mode, depth + 1)
        return 1 - self.hit(e[1], e[2], ctx, mode)

    # --- per kill with the 6-item cap ----------------------------------------------------------
    def triple(self, tc: _TC, ctx, mode, depth=0):
        """For a class that drops at most one item: (no item, an item that is not a hit, a hit)."""
        if self.target.kind == "tc" and tc.name == self.target.tc:
            mode = "any"
        key = (tc.name, self.ckey(ctx), mode)
        if key in self._triple:
            return self._triple[key]
        self._tick(depth)
        if not tc.entries:
            res = (Fraction(1), Fraction(0), Fraction(0))
        elif mode == "hit" and self.lacks(tc):
            res = self.blank(tc) + (Fraction(0),)
        elif tc.picks > 0:
            nd, shares = self.pick_shares(tc)
            a, b, h = nd, Fraction(0), Fraction(0)
            for s, e in shares:
                ea, eb, eh = self.ent_triple(e, ctx, mode, depth)
                a, b, h = a + s * ea, b + s * eb, h + s * eh
            res = (a, b, h)
        else:
            sq = self.seq(tc)
            res = self.ent_triple(sq[0], ctx, mode, depth) if sq else (Fraction(1), Fraction(0), Fraction(0))
        self._triple[key] = res
        return res

    def ent_triple(self, e, ctx, mode, depth):
        if e[0] == "tc":
            sub = self.sub(e[1])
            return self.triple(sub, self.merge(ctx, sub), mode, depth + 1)
        h = self.hit(e[1], e[2], ctx, mode)
        return (Fraction(0), 1 - h, h)

    def run(self, tc: _TC, ctx, mode, vec, depth=0):
        """Run `tc` on vec[k] = chance of having dropped k items (k < cap) and no hit yet. Returns
        (new vec, chance of a hit, chance the drop stopped at cap items without a hit)."""
        if self.target.kind == "tc" and tc.name == self.target.tc:
            mode = "any"
        self._tick(depth)
        if self.max_items(tc) <= 1:
            a, b, h = self.triple(tc, ctx, mode, depth)
            return self._apply_triple(vec, a, b, h)
        if mode == "hit" and self.prune and self.lacks(tc):
            # no hit under tc: only how many items it drops moves the vector (D1009.1)
            new, stop = self._compose(vec, self.counts(tc))
            return new, Fraction(0), stop
        hit = stop = Fraction(0)
        if tc.picks > 0:
            nd, shares = self.pick_shares(tc)
            if mode == "hit" and self.prune:
                # The pick is linear in the vector: NoDrop and every entry with no hit under it act as one
                # run of their item counts, the entries that can hit are walked (D1009.1).
                blank, shares = self.split(tc, nd, shares)
            for _ in range(tc.picks):
                if mode == "hit" and self.prune:
                    new, s2 = self._compose(vec, blank)
                    stop += s2
                else:
                    new = [nd * v for v in vec]
                for s, e in shares:
                    v2, h2, s2 = self.ent_run(e, ctx, mode, vec, depth)
                    new = [x + s * y for x, y in zip(new, v2)]
                    hit += s * h2
                    stop += s * s2
                vec = new
        else:
            for e in self.seq(tc):
                vec, h2, s2 = self.ent_run(e, ctx, mode, vec, depth)
                hit += h2
                stop += s2
        return vec, hit, stop

    def ent_run(self, e, ctx, mode, vec, depth):
        if e[0] == "tc":
            sub = self.sub(e[1])
            return self.run(sub, self.merge(ctx, sub), mode, vec, depth + 1)
        h = self.hit(e[1], e[2], ctx, mode)
        return self._apply_triple(vec, Fraction(0), 1 - h, h)

    def split_miss(self, tc: _TC, nd, shares) -> tuple:
        """A positive pick of `tc` in "hit" mode without the cap: (NoDrop's share plus the shares of the entries
        with no hit under them, [(share, entry)] of the entries that can hit). Kept with the tree memos."""
        key = ("split_miss", id(tc))
        got = self._miss.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        tg = self.target
        blank, rest = nd, []
        for s, e in shares:
            if e[0] == "tc" and self.lacks(self.sub(e[1])) or e[0] != "tc" and (tg.kind == "tc" or e[1] != tg.code):
                blank += s
            else:
                rest.append((s, e))
        res = (blank, rest)
        self._miss[key] = (tc, res)
        return res

    def split(self, tc: _TC, nd, shares) -> tuple:
        """A positive pick of `tc` in "hit" mode: (the item counts of NoDrop and of every entry with no hit under it,
        weighed by their shares, [(share, entry)] of the entries that can hit). Kept with the tree memos."""
        key = ("split", id(tc), self.cap)
        got = self._miss.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        cap, tg = self.cap, self.target
        blank = [nd] + [Fraction(0)] * cap
        rest = []
        for s, e in shares:
            if e[0] == "tc":
                sub = self.sub(e[1])
                if not self.lacks(sub):
                    rest.append((s, e))
                    continue
                dist = self.counts(sub)
            elif tg.kind == "tc" or e[1] != tg.code:
                dist = [Fraction(0)] * (cap + 1)
                dist[1] = Fraction(1)
            else:
                rest.append((s, e))
                continue
            for n, x in enumerate(dist):
                if x:
                    blank[n] += s * x
        res = (blank, rest)
        self._miss[key] = (tc, res)
        return res

    def counts(self, tc: _TC) -> list:
        """For a class that holds no hit (`lacks`): [chance it drops n items, n = 0 .. cap - 1, then cap or more] in
        one run of it as `run` walks it, stopped at self.cap items. The same for every target (D1009.1)."""
        cap = self.cap
        key = (id(tc), self.players, cap)
        got = self._counts.get(key)
        if got is not None and got[0] is tc:
            return got[1]
        if self.max_items(tc) <= 1:
            a, b = self.blank(tc)
            res = [a] + [Fraction(0)] * cap
            res[1] += b
        else:
            res = [Fraction(1)] + [Fraction(0)] * cap

            def ent(e):
                if e[0] == "tc":
                    return self.counts(self.sub(e[1]))
                one = [Fraction(0)] * (cap + 1)
                one[1] = Fraction(1)
                return one
            if tc.picks > 0:
                nd, shares = self.pick_shares(tc)
                for _ in range(tc.picks):
                    new = [nd * x for x in res[:cap]] + [res[cap]]
                    for s, e in shares:
                        body, stop = self._compose(res[:cap], ent(e))
                        for j, x in enumerate(body):
                            if x:
                                new[j] += s * x
                        new[cap] += s * stop
                    res = new
            else:
                for e in self.seq(tc):
                    body, stop = self._compose(res[:cap], ent(e))
                    res = body + [res[cap] + stop]
        self._counts[key] = (tc, res)
        return res

    def _compose(self, vec, dist):
        """`vec` (chance of k items so far, k < cap) followed by a run that drops n items with chance dist[n]
        (dist[cap]: cap or more): (the new vector, the chance the drop stops at cap items)."""
        cap = self.cap
        new = [Fraction(0)] * cap
        stop = Fraction(0)
        for k, v in enumerate(vec):
            if not v:
                continue
            for n in range(cap - k):
                if dist[n]:
                    new[k + n] += v * dist[n]
            rest = dist[cap] + sum(dist[cap - k:cap])
            if rest:
                stop += v * rest
        return new, stop

    def _apply_triple(self, vec, a, b, h):
        new = [a * v for v in vec]
        for k in range(self.cap - 1):
            new[k + 1] += b * vec[k]
        return new, h * sum(vec), b * vec[self.cap - 1]

    def per_kill(self, top: _TC) -> tuple[Fraction, bool]:
        ctx = top.ratios
        if self.max_items(top) <= self.cap:
            return 1 - self.miss(top, ctx, "hit"), False
        # The capped walk starts from the same vector every time, so its answer is kept with the tree memos
        # (D893.4): a ranking asks one boss class's tree for every area it stands in.
        key = ("per_kill", top.name, self.ckey(ctx), self.cap)
        if key in self._miss:
            return self._miss[key]
        vec = [Fraction(0)] * self.cap
        vec[0] = Fraction(1)
        _, hit, _ = self.run(top, ctx, "hit", vec)
        self._miss[key] = (hit, True)
        return hit, True

    def per_call(self, top: _TC) -> tuple[list, Fraction]:
        """One run of `top` stopped at self.cap items: ([chance of k items and no hit, k = 0..cap], chance of
        a hit)."""
        vec = [Fraction(0)] * self.cap
        vec[0] = Fraction(1)
        vec, hit, stop = self.run(top, top.ratios, "hit", vec)
        return vec + [stop], hit

    # --- paths (breakdown) -------------------------------------------------------------------
    def contains(self, tc: _TC, stack=()) -> bool:
        if tc.name in self._contains:
            return self._contains[tc.name]
        if tc.name in stack:
            return False
        tg = self.target
        if tg.kind == "tc" and tc.name == tg.tc:
            res = True
        else:
            res = False
            for _, e in tc.entries:
                if e[0] == "tc":
                    res = self.contains(self.sub(e[1]), stack + (tc.name,))
                else:
                    res = tg.kind != "tc" and e[1] == tg.code
                if res:
                    break
        self._contains[tc.name] = res
        return res

    def paths(self, top: _TC, limit: int):
        # The same walk for the same class, target and players every time: kept with the tree memos (D976.6).
        key = ("paths", id(top), limit)
        got = self._miss.get(key)
        if got is not None and got[0] is top:
            return list(got[1]), got[2]
        res = self._paths(top, limit)
        self._miss[key] = (top, tuple(res[0]), res[1])
        return res

    def _paths(self, top: _TC, limit: int):
        found, visits = [], [0]
        tg = self.target

        def walk(tc, ctx, prob, path):
            visits[0] += 1
            if visits[0] > MAX_PATH_VISITS or len(path) > MAX_DEPTH:
                return
            if tg.kind == "tc" and tc.name == tg.tc:
                found.append((prob, path, ctx, None))
                return
            if tc.picks > 0:
                _, shares = self.pick_shares(tc)
            else:
                sq = self.seq(tc)
                shares = [(Fraction(1), e) for e in dict.fromkeys(sq)] if sq else []
            for s, e in shares:
                if e[0] == "tc":
                    sub = self.sub(e[1])
                    if self.contains(sub):
                        walk(sub, self.merge(ctx, sub), prob * s, path + [sub.name])
                elif tg.kind != "tc" and e[1] == tg.code:
                    found.append((prob * s, path + [e[1]], ctx, e[2]))

        walk(top, top.ratios, Fraction(1), [top.name])
        found.sort(key=lambda x: -x[0])
        return found[:limit], len(found)


# ----------------------------------------------------------------------------------------------
# lookups


def _row_text(t: Tables, r: dict, col: str, fallback: str) -> str:
    """A row's shown name, kept per table set and row (a ranking names the same rows thousands of times, D893.3)."""
    memo = _data(t).__dict__.setdefault("_row_texts", {})
    key = (id(r), col)
    v = memo.get(key)
    if v is None:
        v = memo[key] = text(t, r.get(col, "")) or r.get(fallback, "")
    return v


def _mon_name(t: Tables, r: dict) -> str:
    return _row_text(t, r, "NameStr", "Id")


def _su_name(t: Tables, r: dict) -> str:
    return text(t, r.get("Name", "")) or r.get("Superunique", "")


# What a name resolves to depends only on the tables, so each _Data keeps its answers (a ranking asks the same
# names hundreds of times, D854.1). Bounded: a public caller can send any text.
_RESOLVED_MAX = 4096


def _memo(d: _Data, key: tuple, fn):
    memo = d.__dict__.setdefault("_resolved", {})
    if key in memo:
        return memo[key]
    out = fn()
    if len(memo) >= _RESOLVED_MAX:
        memo.clear()
    memo[key] = out
    return out


def _resolve_source(d: _Data, source: str, diff: int):
    return _memo(d, ("source", source, diff), lambda: _resolve_source_uncached(d, source, diff))


def _resolve_item(d: _Data, item: str) -> _Target:
    return _memo(d, ("item", item), lambda: _resolve_item_uncached(d, item))


def _resolve_source_uncached(d: _Data, source: str, diff: int):
    t = d.t
    s = (source or "").strip()
    if not s:
        raise ValueError("give a monster, super unique or treasure class")
    if len(s) > 80:
        raise ValueError("source name too long")
    sus = d.superuniques
    su_exact = [r for r in sus if score(s, r.get("Superunique", ""), _su_name(t, r)) == 4]
    if su_exact:
        return "superunique", su_exact[0]
    mon_id = [r for r in d.monstats if r.get("Id", "").strip().lower() == s.lower()]
    mon_exact = mon_id or [r for r in d.monstats if score(s, _mon_name(t, r)) == 4]
    if mon_exact:
        r = mon_exact[0]
        # a class used by exactly one super unique whose name the query also matches ("Countess")
        owners = [u for u in sus if u.get("Class", "").strip().lower() == r.get("Id", "").strip().lower()]
        if len(owners) == 1 and score(s, owners[0].get("Superunique", ""), _su_name(t, owners[0])):
            return "superunique", owners[0]
        with_tc = [m for m in mon_exact if m.get("TreasureClass1" + DIFF_SUFFIX[diff], "").strip()]
        return "monster", (with_tc or mon_exact)[0]
    tc_name = d.tc_lower.get(s.lower())
    if tc_name is None and d.tc(s) is not None:
        tc_name = s
    if tc_name is not None:
        # "Baal" in Hell means "Baal (H)": take the difficulty's own row when there is one
        if diff > 0 and not tc_name.rstrip().endswith(("(N)", "(H)")):
            for v in (f"{tc_name} {DIFF_SUFFIX[diff]}", f"{tc_name}{DIFF_SUFFIX[diff]}"):
                if v in d.tcs:
                    return "tc", v
        return "tc", tc_name
    cands = [("superunique", r, (r.get("Superunique", ""), _su_name(t, r))) for r in sus]
    cands += [("monster", r, (r.get("Id", ""), _mon_name(t, r))) for r in d.monstats]
    best, n = best_matches(s, cands, lambda c: c[2], limit=6)
    if not best:
        raise ValueError(f"no monster, super unique or treasure class matches {s[:40]!r}")
    top = score(s, *best[0][2])
    tied = [c for c in best if score(s, *c[2]) == top]
    names = list(dict.fromkeys(c[2][1] or c[2][0] for c in tied))
    if len(names) > 1:
        raise ValueError(f"{s[:40]!r} matches several: " + ", ".join(names[:5]) + "; be more specific")
    return tied[0][0], tied[0][1]


def _resolve_item_uncached(d: _Data, item: str) -> _Target:
    t = d.t
    s = (item or "").strip()
    if not s:
        raise ValueError("give an item")
    if len(s) > 80:
        raise ValueError("item name too long")
    if s in d.items:
        return _Target("base", code=s, name=_item_name(t, s))
    cands = []
    for i, r in enumerate(d.unique_rows):
        code = r.get("code", "").strip()
        if code in d.items and num(r.get("enabled", "")) == 1:
            cands.append(("unique", i, code, (r.get("index", ""), text(t, r.get("index", "")))))
    for i, r in enumerate(d.set_rows):
        code = r.get("item", "").strip()
        if code in d.items:
            cands.append(("set", i, code, (r.get("index", ""), text(t, r.get("index", "")))))
    for code in d.item_order:
        idef = t.item(code)
        cands.append(("base", None, code, (idef.name if idef else code, _item_name(t, code))))
    # "Ber" / "Ist": runes are what people mean (the base name is "<name> Rune")
    rune = [c for c in cands if c[0] == "base" and norm(c[3][1]) == norm(s + " rune")]
    if len(rune) == 1:
        return _Target("base", code=rune[0][2], name=rune[0][3][1])
    best, _ = best_matches(s, cands, lambda c: c[3], limit=8)
    if not best:
        tc = d.tc_lower.get(s.lower()) or (s if d.tc(s) is not None else None)
        if tc:
            return _Target("tc", name=tc, tc=tc)
        raise ValueError(f"no item matches {s[:40]!r}")
    top = score(s, *best[0][3])
    tied = [c for c in best if score(s, *c[3]) == top]
    if top < 4:
        tc = d.tc_lower.get(s.lower()) or (s if d.tc(s) is not None else None)
        if tc:
            return _Target("tc", name=tc, tc=tc)
    if len(tied) > 1 and all(c[0] == "base" for c in tied):
        # a base that can drop wins over one that cannot (PD2's old runes, quest items)
        live = [c for c in tied if d.items[c[2]]["spawnable"]]
        tied = live if len(live) == 1 else tied
    if len(tied) > 1 and top < 4:
        names = list(dict.fromkeys(c[3][1] or c[3][0] for c in tied))
        if len(names) > 1:
            raise ValueError(f"{s[:40]!r} matches several items: " + ", ".join(names[:5]) + "; be more specific")
    kind, row, code, names = tied[0]
    return _Target(kind, code=code, row=row, name=names[1] or names[0])


def _resolve_area(d: _Data, area) -> dict:
    t = d.t
    s = str(area).strip()
    if s.isdigit():
        by_id = d.__dict__.get("_levels_by_id")
        if by_id is None:
            by_id = {}
            for r in d.levels:
                by_id.setdefault(r.get("Id", "").strip(), r)      # the first row of an id, as the scan found
            d.__dict__["_levels_by_id"] = by_id
        if s in by_id:
            return by_id[s]
        raise ValueError(f"no area with id {s}")
    rows = [r for r in d.levels if r.get("Name", "").strip()]
    best, _ = best_matches(s, rows, lambda r: (r.get("Name", ""), text(t, r.get("LevelName", ""))), limit=6)
    if not best:
        raise ValueError(f"no area matches {s[:40]!r}")
    top = score(s, best[0].get("Name", ""), text(t, best[0].get("LevelName", "")))
    tied = [r for r in best if score(s, r.get("Name", ""), text(t, r.get("LevelName", ""))) == top]
    if len(tied) > 1 and top < 4:
        raise ValueError(f"{s[:40]!r} matches several areas: "
                         + ", ".join(text(t, r.get("LevelName", "")) or r.get("Name", "") for r in tied[:5]))
    return tied[0]


SU_NO_AREA = ("neither a level preset nor the game's code places this super unique: its area, and so its "
              "level, is not known")


def su_homes(t: Tables, su: dict, diff: int) -> list[dict]:
    """The Levels rows a super unique (a SuperUniques row) stands in, highest level in `diff` first (D867.1)."""
    return _su_homes(_data(t), su, diff)


def _su_homes(d: "_Data", su: dict, diff: int) -> list[dict]:
    ids = d.su_areas.get(su.get("Superunique", "").strip().lower(), ())
    rows = [d.level_by_id[i] for i in ids if i in d.level_by_id and _area_level(d.level_by_id[i], diff)]
    return sorted(rows, key=lambda r: -_area_level(r, diff))


def _area_level(r: dict, diff: int) -> int:
    return num(r.get(f"MonLvl{diff + 1}Ex", ""))


def _area_label(t: Tables, r: dict) -> str:
    return _row_text(t, r, "LevelName", "Name")


# ----------------------------------------------------------------------------------------------
# ProjectDiablo.dll rules (DECISIONS 56)


def _is_map_area(lid: int) -> bool:
    lo, hi, skip = MAP_AREAS
    return lo <= lid <= hi and lid not in skip


def _pd2_roll_one_in(unique: int, set_: int, players: int) -> int:
    """ProjectDiablo.dll 10375F50 / 10375F20: the roll succeeds when rand % (S * U') < 1, so it is
    1 in S * U'. 0 = no roll."""
    if not 1 <= unique <= 0xFFFE:
        return 0
    if players > 1:
        unique = unique * PD2_PLAYER_SCALE[players - 1] // 127
    s = set_ if 2 <= set_ <= 0xFFFE else 1
    return max(s * unique, 0)


def _pd2_roll(d: _Data, code: str, diff: int, players: int, mon: dict | None, arow: dict | None,
              corrupted: bool, mult: int = 1):
    """PD2's own per-kill roll for item `code`: (chance, detail or None). mult: the hook's threshold
    (context +0x50: 2 in a skirmish map for a monster that is not a map boss, else 1)."""
    for c, first, per_diff, name, cond in PD2_ROLLS:
        if c != code:
            continue
        idx = first + (diff if per_diff else 0)
        if idx >= len(d.tc_order) or d.tc_order[first].name != name:
            return Fraction(0), {"counted": False,
                                 "why": f"PD2 rolls this item from TreasureClassEx row {first} ({name!r}), "
                                        f"which this build's table does not have there"}
        tc = d.tc_order[idx]
        detail = {"row": tc.name, "unique": tc.ratios[0], "set": tc.ratios[1]}
        if cond:
            detail["condition"] = COND_TEXT[cond]
        ok, why = True, None
        if cond in ("undead", "demon"):
            if mon is None:
                ok, why = False, "no monster"
            elif cond == "undead":
                ok = bool(num(mon.get("lUndead", "")) or num(mon.get("hUndead", "")))
            else:
                ok = bool(num(mon.get("demon", "")))
        elif cond == "pandemonium":
            if arow is None:
                ok, why = False, "give area (Levels 125-127) to count it"
            else:
                ok = num(arow.get("Id", "")) in PANDEMONIUM
        elif cond == "corrupted":
            ok = corrupted
            if not ok:
                why = "pass corrupted=true if the area is the corrupted zone"
        n = _pd2_roll_one_in(tc.ratios[0], tc.ratios[1], players) if ok else 0
        if ok and not n:
            why = "this row's Unique is 0: no roll in this difficulty"
        detail["counted"] = bool(n)
        if n:
            detail["one_in"] = _one_in(n, mult)
            if mult > 1:
                detail["skirmish"] = "x2 (map_glob_skirmish_mode)"
        elif why:
            detail["why"] = why
        return (Fraction(min(mult, n), n) if n else Fraction(0)), detail
    return Fraction(0), None


def _one_in(n: int, mult: int = 1):
    v = Fraction(n, mult)
    return int(v) if v.denominator == 1 else round(float(v), 1)


def _map_tier_of(lid: int) -> int:
    """1-3 map tiers, 4 dungeons, 5 unique maps, 0 another map area (uber levels and the like)."""
    for k, areas in MAP_TIERS.items():
        if lid in areas:
            return k
    return 0


def _row(d: _Data, idx: int, name: str) -> _TC | None:
    """TreasureClassEx row `idx` when it is `name` (a table that moved its rows is reported, not counted)."""
    if 0 <= idx < len(d.tc_order) and d.tc_order[idx].name == name:
        return d.tc_order[idx]
    return None


def _row_roll(d: _Data, idx: int, name: str, players: int, mult: int, what: str, share: Fraction = Fraction(1)):
    """A roll of the death hook on row `idx` (10375F50), for one of `1/share` items: (chance, detail)."""
    tc = _row(d, idx, name)
    detail = {"roll": what, "row": name}
    if tc is None:
        return Fraction(0), dict(detail, counted=False,
                                 why=f"TreasureClassEx row {idx} is not {name!r} in this build")
    n = _pd2_roll_one_in(tc.ratios[0], tc.ratios[1], players)
    detail.update(unique=tc.ratios[0], set=tc.ratios[1], counted=bool(n))
    if not n:
        return Fraction(0), dict(detail, why="this row's Unique is 0: no roll")
    p = Fraction(min(mult, n), n) * share
    detail["one_in"] = _one_in(n, mult) if share == 1 else _fmt(p)["one_in"]
    if share != 1:
        detail["of_items"] = share.denominator
    if mult > 1:
        detail["skirmish"] = "x2 (map_glob_skirmish_mode)"
    return p, detail


def _unique_map_roll(d: _Data, boss_set, players: int, mult: int):
    """PD2's unique-map roll (10379E3C, row 1021 for map bosses "a".."d" at 10379E48, else 1020), whose item
    10381580 picks one of the eight UNIQUE_MAP_CODES evenly and makes it unique from its fixed row."""
    row = UNIQUE_MAP_BOSS_ROW if boss_set in ("a", "b", "c", "d") else UNIQUE_MAP_ROW
    return _row_roll(d, row[0], row[1], players, mult, "unique map (one of 8)", Fraction(1, len(UNIQUE_MAP_CODES)))


def _delayed_miss(d: _Data, target: _Target, tc: _TC, ilvl: int, players: int, n: int):
    """The delayed-drop loop (103727F0 / 103728B0) on `tc`: ([chance that r items to go all miss, r = 0..n],
    chance that one call hits). MF 0: the drop's player unit is the boss or an object."""
    calc = _Calc(d, target, ilvl, 0, players, False)
    calc.cap = DELAYED_PER_CALL
    # Kept with the calc's tree memos, whose key already holds the target, the players and (for a unique or set
    # item) the item level (D976.3): a map page asks it again for every monster and rune.
    key = ("delayed", tc.name, n, calc.cap)
    if key in calc._miss:
        miss, hit = calc._miss[key]
        return list(miss), hit
    m, hit = calc.per_call(tc)
    keep = 1 - m[0]
    miss = [Fraction(1)]
    for r in range(1, n + 1):
        miss.append(sum(m[k] * miss[max(r - k, 0)] for k in range(1, len(m))) / keep if keep else Fraction(1))
    calc._miss[key] = (tuple(miss), hit)
    return miss, hit


def _delayed_drops(d: _Data, target: _Target, boss_set: str, ilvl: int, players: int):
    """A dungeon boss's delayed drops (103727F0, D303.1): (chance of at least one hit, detail).

    Calls of the stock TC drop on the row, each stopped at 3 items, until the items dropped reach the count:
    miss(r) = sum over k of P(k items, no hit) * miss(r - k), with miss(r <= 0) = 1; a call with no item
    (k = 0) comes back with r unchanged, so its share divides out. The boss is the "player" of the drop: MF is
    its own stat 80 plus its owner's (D2Game 6FC2F2F0; a boss has neither: 0), and the party for NoDrop is 1
    (6FC41260 finds no player behind it)."""
    n, idx, name = DUNGEON_BOSS_DELAYED[boss_set]
    tc = _row(d, idx, name)
    if tc is None:
        return Fraction(0), {"treasure_class": name, "items": n, "per_call": DELAYED_PER_CALL, "mf": 0,
                             "nodrop_players": players, "counted": False,
                             "why": f"TreasureClassEx row {idx} is not {name!r} in this build"}
    return _delayed_tc(d, target, n, tc, ilvl, players)


def _delayed_tc(d: _Data, target: _Target, n: int, tc: _TC, ilvl: int, players: int):
    """`n` delayed items of treasure class `tc` through 103727F0 (see `_delayed_drops`); the dungeon bosses
    (D303.1) and the Djinn / Zoltun Kulle bosses' death script (D364.1) both schedule it."""
    detail = {"treasure_class": tc.name, "items": n, "per_call": DELAYED_PER_CALL, "mf": 0,
              "nodrop_players": players}
    miss, hit = _delayed_miss(d, target, tc, ilvl, players, n)
    p = 1 - miss[n]
    detail.update(counted=True, per_call_chance=_f(hit), chance=_f(p))
    return p, detail


def _stat_ok(d: _Data, sid: int, name: str) -> bool:
    return d.stats.get(sid, {}).get("Stat", "").strip() == name


def _area_level_stat(d: _Data) -> int | None:
    """The ItemStatCost row of map_glob_arealevel (its Divide value), found once per table set: every
    drop_chance asks for it, and a ranking makes thousands of calls (D873.4)."""
    memo = d.__dict__
    if "_area_level_sid" not in memo:
        memo["_area_level_sid"] = next((sid for sid, r in d.stats.items()
                                        if r.get("Divide", "").strip() == AREA_LEVEL_DIVIDE), None)
    return memo["_area_level_sid"]


def _map_affix_types(d: _Data) -> set:
    """Item types a map affix names: those any map base (Misc type t1m..t5m) belongs to."""
    if getattr(d, "_affix_types", None) is not None:
        return d._affix_types
    maps = [c for c, it in d.items.items() if re.fullmatch(r"t[1-5]m", it["type"])]
    out = set()
    for fname in ("MagicPrefix.txt", "MagicSuffix.txt"):
        for r in d.t.extra(fname):
            for i in range(1, 8):
                it = r.get(f"itype{i}", "").strip()
                if it and it not in out and any(d.t.is_type(c, it) for c in maps[:40]):
                    out.add(it)
    d._affix_types = out
    return out


def _mod_stats(d: _Data, name: str) -> list[int]:
    """The stat ids a map modifier names: an ItemStatCost stat, a Properties code or a map affix name."""
    q = norm(name)
    if q in d.stat_by_norm:
        return [d.stat_by_norm[q]]

    def prop_stats(code):
        p = d.t.properties.get(code) or {}
        return [d.stat_by_norm[norm(p.get(f"stat{k}", ""))] for k in range(1, 8)
                if norm(p.get(f"stat{k}", "")) in d.stat_by_norm]
    for code in d.t.properties:
        if norm(code) == q and prop_stats(code):
            return prop_stats(code)
    types = _map_affix_types(d)
    found: list[int] = []
    for fname in ("MagicPrefix.txt", "MagicSuffix.txt"):
        for r in d.t.extra(fname):
            if norm(r.get("Name", "")) != q or not any(r.get(f"itype{i}", "").strip() in types for i in range(1, 8)):
                continue
            for i in range(1, 4):
                for sid in prop_stats(r.get(f"mod{i}code", "").strip()):
                    if sid not in found:
                        found.append(sid)
    if len(found) == 1:
        return found
    rule = [s for s in found if s in _rule_stats(d)]
    if len(rule) == 1:
        return rule
    if found:
        raise ValueError(f"{name[:40]!r} sets several stats ({', '.join(d.stats[s]['Stat'] for s in found)}): "
                         f"name one, e.g. '{d.stats[found[0]]['Stat']} 5'")
    raise ValueError(f"no map modifier matches {name[:40]!r}: use a stat such as map_mon_dropweapons or "
                     f"map_glob_dropbonus, or an affix such as 'of the Smith'")


def _rule_stats(d: _Data) -> set:
    out = {STAT_DROPBONUS[0], STAT_SKIRMISH[0]} | {m[0] for m in MAP_MOD_DROPS}
    al = _area_level_stat(d)
    if al is not None:
        out.add(al)
    return out


_MOD_RE = re.compile(r"^\s*(.*?)\s*[:=]?\s*\+?(-?\d+)\s*%?\s*$")


def _parse_mods(d: _Data, mods) -> tuple[dict, list]:
    """map_mods -> ({stat id: value}, [as read]). The same stat twice adds up, as stats on an item do."""
    if mods is None:
        return {}, []
    if isinstance(mods, str) or not isinstance(mods, (list, tuple)):
        raise ValueError("map_mods must be a list such as ['map_mon_dropweapons 5', 'map_glob_dropbonus 50']")
    if len(mods) > MAX_MAP_MODS:
        raise ValueError(f"at most {MAX_MAP_MODS} map modifiers")
    vals: dict = {}
    shown = []
    for m in mods:
        if not isinstance(m, str) or not m.strip() or len(m) > 80:
            raise ValueError("each map modifier is a short text such as 'map_mon_dropweapons 5'")
        mm = _MOD_RE.match(m)
        if not mm or not mm.group(1):
            raise ValueError(f"{m[:40]!r}: give the modifier and its value, e.g. 'map_glob_dropbonus 50'")
        v = int(mm.group(2))
        if not -1000 <= v <= 1000:
            raise ValueError("a map modifier's value must be from -1000 to 1000")
        for sid in _mod_stats(d, mm.group(1)):
            vals[sid] = vals.get(sid, 0) + v
            shown.append(f"{d.stats[sid]['Stat']} {v}")
    return vals, shown


# ----------------------------------------------------------------------------------------------
# public


def _ds_hit(d: _Data, target: _Target, code: str, quality: int, ilvl, row, mf: int, eff: int, hb: bool) -> Fraction:
    """Share of one death-script drop (base `code`, quality, item level, forced UniqueItems row) that is the target."""
    if target.kind == "base":
        return Fraction(1 if code == target.code else 0)
    if target.kind != "unique" or code != target.code:
        return Fraction(0)     # a set item or a treasure class: no script drops one by code
    if row is not None:
        return Fraction(1 if row == target.row else 0)
    if quality != 7 or target.dropped:
        return Fraction(0)
    c = _Calc(d, target, ilvl, mf, eff, hb)
    return c._share(c.unique_pool(code), target.row)


def _ds_random_rows(d: _Data, socketed: bool = False) -> list[int]:
    """10377020 / 10378C80: a picked row counts when its flags (enabled, nolimit, carry1, ladder) are not all 0,
    rarity >= 1 and lvl 1-99. `socketed` (103772E0, D362.1): and its base's gemsockets is 1 or more."""
    out = []
    for i, r in enumerate(d.unique_rows):
        if any(num(r.get(k, "")) for k in ("enabled", "nolimit", "carry1", "ladder")) \
                and num(r.get("rarity", "")) >= 1 and 1 <= num(r.get("lvl", "")) <= 99:
            if socketed and d.items.get(r.get("code", "").strip(), {}).get("gemsockets", 0) < 1:
                continue
            out.append(i)
    return out


def _death_script(d: _Data, t: Tables, target: _Target, cls: int, diff: int, u: int, mlvl, mf: int, eff: int,
                  hb: bool, own_p: Fraction, tier: int, players: int = 1, low_life_think: bool = False):
    """The killed monster's own death script (10378DF0, D302.1): (miss factor, detail, skips PD2's rolls)."""
    sc = DEATH_SCRIPTS[cls]
    detail = {"class": cls, "script": sc["handler"], "does": sc["does"], "plain": sc["plain"], "rule": sc["rule"]}
    counted, uncounted = [], []
    factor, skip = Fraction(1), False
    rc_cache: dict = {}

    def row_p(idx, name):
        if (idx, name) not in rc_cache:
            tc = _row(d, idx, name)
            rc_cache[(idx, name)] = None if tc is None else \
                _Calc(d, target, mlvl if mlvl is not None else 0, mf, eff, hb).per_kill(tc)[0]
        return rc_cache[(idx, name)]

    for eff_ in sc["effects"]:
        kind = eff_[0]
        if kind == "skip_pd2":
            skip = detail["skips_pd2_rules"] = True
        elif kind == "named":
            uncounted.append(eff_[1])
        elif kind in ("items", "grp_items"):
            if kind == "grp_items":      # the chance comes from the monster's own MonStats row
                grp = [num(d.mon_rows[cls].get(k, "")) & 0xFF for k in ("MinGrp", "MaxGrp")]
                detail["group"] = {"MinGrp": grp[0], "MaxGrp": grp[1]}
                eff_ = _items(eff_[1], Fraction(SHADOW_KEY_ROLL[0] // (sum(grp) or 1), SHADOW_KEY_ROLL[1]),
                              ((_F1, eff_[2], 7, 130, None, None),))
            _, label, chance, outcomes, when = eff_
            c = chance(diff, u) if callable(chance) else chance
            share = sum((sh * _ds_hit(d, target, code, q, mlvl if lv is None else lv, row, mf, eff, hb)
                         for sh, code, q, lv, row, uname in outcomes), Fraction(0))
            for sh, code, q, lv, row, uname in outcomes:
                if row is not None and d.unique_rows[row].get("index", "").strip() != uname:
                    uncounted.append(f"{label}: UniqueItems row {row} is not {uname!r} in this build")
                    share = Fraction(0)
            if c and share:
                factor *= 1 - c * share
                e = {"roll": label, "chance": _f(c * share)}
                if when:
                    e["when"] = {"last": "on the kill that finishes the set (see does)",
                                 "first": "first kill in the game", "uber": f"uber_difficulty {u}"}[when]
                counted.append(e)
            elif share and when == "uber":
                counted.append({"roll": label, "chance": 0, "when": f"uber_difficulty {u}: no roll"})
        elif kind == "tcs":
            miss = Fraction(0)
            for sh, rows in eff_[2]:
                m = Fraction(1)
                for idx, name in rows:
                    rp = row_p(idx, name)
                    if rp is None:
                        uncounted.append(f"TreasureClassEx row {idx} is not {name!r} in this build")
                        continue
                    m *= 1 - rp
                miss += sh * m
            if miss != 1:
                factor *= miss
                counted.append({"roll": eff_[1], "chance": _f(1 - miss)})
        elif kind == "tier_tcs":
            counts = eff_[2].get(tier)
            if counts is None:
                uncounted.append(f"{eff_[1]}: give map_tier (1-3) or the map area")
                continue
            m = Fraction(1)
            for n, (idx, name) in zip(counts, eff_[3]):
                rp = row_p(idx, name)
                if rp is None:
                    uncounted.append(f"TreasureClassEx row {idx} is not {name!r} in this build")
                    continue
                m *= (1 - rp) ** n
            if m != 1:
                factor *= m
                counted.append({"roll": f"{eff_[1]} (tier {tier}: " + ", ".join(
                    f"{n} x {name}" for n, (_, name) in zip(counts, eff_[3]) if n) + ")", "chance": _f(1 - m)})
        elif kind == "delayed":
            _, n, col = eff_
            name = d.mon_rows[cls].get(col, "").strip()
            tc = d.tcs.get(name)
            if tc is None or tc.idx < 0:
                if name:     # an empty column is index 0xFFFF in the record: the script schedules nothing
                    uncounted.append(f"its delayed drops: MonStats {col} {name!r} is not a TreasureClassEx row")
                continue
            # The boss is the drop's player unit, so no one's party: NoDrop counts 1 + (players - 1) // 2.
            dp, dl = _delayed_tc(d, target, n, tc, mlvl if mlvl is not None else 0,
                                 min(1 + (players - 1) // 2, players))
            detail["delayed_drops"] = dl
            factor *= 1 - dp
            if dp:
                counted.append({"roll": f"{n} delayed items of {tc.name} (3 at a time, MF 0, item level {mlvl})",
                                "chance": _f(dp)})
        elif kind == "delayed_count":
            # 103727F0 with a count of base + rand() % span at the monster's own level (ShadowRathma, D1034.4);
            # the monster is the drop's player unit, so NoDrop counts 1 + (players - 1) // 2.
            _, label, (idx, name), (base, span) = eff_
            tc = _row(d, idx, name)
            if tc is None:
                uncounted.append(f"{label}: TreasureClassEx row {idx} is not {name!r} in this build")
                continue
            if mlvl is None:     # no MonStats level of its own (ShadowRathma): it is the map's
                uncounted.append(f"{label}: at the monster's level, which is its map's; give monster_level or "
                                 "the area")
                continue
            ilvl, dplayers = mlvl, min(1 + (players - 1) // 2, players)
            miss_r, hit = _delayed_miss(d, target, tc, ilvl, dplayers, base + span - 1)
            m = sum((_crt(span, k) * miss_r[base + k] for k in range(span)), Fraction(0))
            if m != 1:
                factor *= m
                counted.append({"roll": label, "chance": _f(1 - m), "treasure_class": name,
                                "items": f"{base}-{base + span - 1}", "per_call": DELAYED_PER_CALL,
                                "per_call_chance": _f(hit), "mf": 0, "item_level": ilvl})
        elif kind == "reward":
            # 10376C00 -> 103728B0 (D363.1): the count is base + rand() % span, each count weighed by the
            # CRT's rand(); the object is the drop's player unit, so NoDrop counts 1 + (players - 1) // 2.
            _, label, (idx, name), (base, span), (lid, lname) = eff_
            tc = _row(d, idx, name)
            lrow = next((r for r in d.levels if num(r.get("Id", "")) == lid), None)
            if tc is None:
                uncounted.append(f"{label}: TreasureClassEx row {idx} is not {name!r} in this build")
                continue
            if lrow is None or lrow.get("Name", "").strip() != lname:
                uncounted.append(f"{label}: Levels row {lid} is not {lname!r} in this build")
                continue
            ilvl, dplayers = max(_area_level(lrow, diff), 1), min(1 + (players - 1) // 2, players)
            miss_r, hit = _delayed_miss(d, target, tc, ilvl, dplayers, base + span - 1)
            m = sum((_crt(span, k) * miss_r[base + k] for k in range(span)), Fraction(0))
            if m != 1:
                factor *= m
                counted.append({"roll": label, "chance": _f(1 - m), "treasure_class": name,
                                "items": f"{base}-{base + span - 1}", "per_call": DELAYED_PER_CALL,
                                "per_call_chance": _f(hit), "mf": 0, "item_level": ilvl,
                                "nodrop_players": dplayers,
                                "when": "on the kill that finishes the set (see does)"})
        elif kind == "full":
            # 945 (D1202.1): its think (1035A430) drops once per 10% of life lost, the death script 10378D80 the
            # rest of the 9, so 9 always; a think that sees life % 0 (D2Common 11027 truncates: under 1%) makes
            # one more, which the death script (nothing at 9 or more) leaves: counted with low_life_think.
            n, more = eff_[1], eff_[2] if len(eff_) > 2 else 0
            if more and low_life_think:
                n += more
            elif more:
                uncounted.append(f"{more} more full drop{'s' if more > 1 else ''} of its own treasure class when a "
                                 "think sees it below 1% of its life (life % 0): give low_life_think")
            if own_p:
                factor *= (1 - own_p) ** n
                counted.append({"roll": f"{n} more full drops of its own treasure class",
                                "chance": _f(1 - (1 - own_p) ** n)})
        elif kind == "random_uniques":
            _, passes, forced, ilvl, tries, socketed = eff_
            rows = _ds_random_rows(d, socketed)
            if not rows or target.kind not in ("base", "unique"):
                continue
            n_all, e = len(d.unique_rows), len(rows)
            ok = 1 - (1 - Fraction(e, n_all)) ** tries   # a pass finds a row within its tries
            if target.kind == "unique" and forced:
                q = ok / e if target.row in rows else Fraction(0)
            else:
                nb = sum(1 for i in rows if d.unique_rows[i].get("code", "").strip() == target.code)
                q = ok * nb / e
                if target.kind == "unique" and q:
                    q *= _ds_hit(d, target, target.code, 7, ilvl, None, mf, eff, hb)
            if q:
                miss = sum((sh * (1 - q) ** n for sh, n in passes), Fraction(0))
                factor *= miss
                counted.append({"roll": "random uniques (" + " or ".join(str(n) for _, n in passes)
                                + (", the picked row" if forced else ", a unique of the picked row's base")
                                + f"; {e} of {n_all} rows qualify"
                                + (", bases that take sockets only" if socketed else "") + ")",
                                "chance": _f(1 - miss)})
    if counted:
        detail["counted"] = counted
    if uncounted:
        detail["not_counted"] = uncounted
    return factor, detail, skip


def drop_chance(t: Tables, source: str, item: str, difficulty: str = "hell", mf: int = 0,
                players: int = 1, party: int = 1, monster_level: int | None = None,
                kind: str | None = None, area: str | None = None, limit: int = 3,
                corrupted: bool = False, map_tier: int | None = None, map_mods: list | None = None,
                joined: int | None = None, uber_difficulty: int | None = None, paths: bool = True,
                dropped: list | None = None, low_life_think: bool = False) -> dict:
    """Chance that one kill of `source` (a MonStats monster, a super unique or a treasure class
    name) drops `item` (an item code, a base or rune name, a unique or set item name, or a treasure
    class such as "armo45" / "Runes 15"), from the installed build's tables and the rules
    ProjectDiablo.dll adds (DECISIONS 56).

    players: players in the game (the /players setting in single player); party: party members
    alive in the same area, you included. kind: normal/champion/berserk (a berserker champion)/unique/quest for a regular monster.
    monster_level: the killed monster's level (champion/unique bonus included) = the item level;
    area: the Levels.txt area the monster is in, for its Nightmare/Hell level. limit: paths shown.
    corrupted: the area is the game's corrupted zone (its area level 85 and PD2's corrupted-zone rolls).
    map_tier: the map being run, 1-3, 4 = dungeon, 5 = unique map (or give a map area); map_mods: its
    modifiers as "stat value" texts, e.g. ["map_mon_dropweapons 5", "map_glob_dropbonus 50"] (an ItemStatCost
    stat, a Properties code or a map affix name such as "of the Smith"). See D276.1.
    joined: player characters that have entered this game since it was made, leavers included (PD2's
    per-kill rolls count these, not `players`; 1 in single player whatever /players says). Default: players.
    uber_difficulty: the uber_difficulty stat (0-2, D614.1) of the item that opened Uber Diablo's, Rathma's or Lucion's
    level; their death scripts read it (D302.1). Default 0.
    paths: False leaves out the breakdown's paths and the quality on the likeliest path for a base or a treasure
    class (D893.1): the drop finder's rankings read neither. A unique or set item keeps them, its notes read the
    likeliest path. The chance, notes and rules are the same either way.
    dropped: unique items (names or UniqueItems rows) that already dropped in this game (D1040.2). A unique roll
    that picks one fails and the item becomes rare (brain entry unique-roll-already-dropped-row-becomes-rare): a
    listed target drops only where its row is named, and the breakdown gives the share of the unique roll that
    becomes rare. Default: none has.
    low_life_think: the Treasure Fallen (treasurefallenMap) had a think while below 1% of its life (life % 0), which
    makes a tenth extra drop of its treasure class on top of the 9 it always makes (D1202.1). Default: it had none.
    """
    d = _data(t)
    diff = difficulty_index(difficulty)
    if diff is None:
        diff = 2
    for name, v, lo, hi in (("mf", mf, -99, 10000), ("players", players, 1, 8), ("party", party, 1, 8),
                            ("limit", limit, 1, 10), ("joined", 1 if joined is None else joined, 1, 255)):
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise ValueError(f"{name} must be a whole number from {lo} to {hi}")
    if party > players:
        raise ValueError("party cannot be larger than players")
    if monster_level is not None and (not isinstance(monster_level, int) or not 1 <= monster_level <= 255):
        raise ValueError("monster_level must be a whole number from 1 to 255")
    if kind is not None:
        kind = str(kind).strip().lower()
        if kind not in KINDS:
            raise ValueError("kind must be normal, champion, berserk, unique or quest")
    if not isinstance(corrupted, bool):
        raise ValueError("corrupted must be true or false")
    if not isinstance(low_life_think, bool):
        raise ValueError("low_life_think must be true or false")
    if uber_difficulty is not None and (not isinstance(uber_difficulty, int) or isinstance(uber_difficulty, bool)
                                        or not 0 <= uber_difficulty <= UBER_DIFFICULTY_MAX):
        raise ValueError(UBER_DIFFICULTY_REFUSED)
    if map_tier is not None and (not isinstance(map_tier, int) or isinstance(map_tier, bool)
                                 or not 1 <= map_tier <= 5):
        raise ValueError("map_tier must be 1, 2, 3, 4 (dungeon) or 5 (unique map)")
    notes: list[str] = []
    arow = _resolve_area(d, area) if area is not None else None
    aid = num(arow.get("Id", "")) if arow is not None else None
    in_map = map_tier is not None or (aid is not None and _is_map_area(aid))
    tier = map_tier if map_tier is not None else (_map_tier_of(aid) if in_map else 0)
    if map_tier is not None and aid is not None:
        if not _is_map_area(aid):
            raise ValueError(f"{_area_label(t, arow)} is not a map area")
        if _map_tier_of(aid) != map_tier:
            raise ValueError(f"{_area_label(t, arow)} is not a tier {map_tier} map"
                             + (f" (it is tier {_map_tier_of(aid)})" if _map_tier_of(aid) else ""))
    mods, mods_shown = _parse_mods(d, map_mods)
    if map_mods and not in_map:
        raise ValueError("map_mods need a map: give map_tier or a map area")
    if in_map and corrupted:
        raise ValueError("a map is never the corrupted zone")
    # pd2save.gamedata.dropfinder (D854.1) hands over what it already resolved: a Source and a _Target.
    src_kind, src = (source.kind, source.row) if isinstance(source, Source) else _resolve_source(d, source, diff)
    target = item if isinstance(item, _Target) else _resolve_item(d, item)
    gone = _dropped_rows(d, dropped)
    if target.kind == "unique" and target.row in gone and limited(d, target.code, target.row):
        target = _Target(target.kind, target.code, target.row, target.name, target.tc, dropped=True)
    sfx = DIFF_SUFFIX[diff]
    mon = None
    info: dict = {"difficulty": DIFFICULTIES[diff]}

    # --- the treasure class and the monster level -------------------------------------------
    if src_kind == "tc":
        tc_name = src
        info["source"] = {"type": "treasure class", "name": src}
        if kind:
            notes.append("kind is ignored for a treasure class")
        lvl_kind = None
    elif src_kind == "superunique":
        mon = d.mon_by_id.get(src.get("Class", "").strip().lower())
        tc_name = class_name(d, "superunique", src, diff)
        info["source"] = {"type": "super unique", "name": _su_name(t, src), "class": src.get("Class", "").strip()}
        if kind and kind != "unique":
            notes.append("kind is ignored for a super unique")
        lvl_kind = "superunique"
    else:
        mon = src
        k = kind or "normal"
        tc_name = class_name(d, "monster", mon, diff, k)
        info["source"] = {"type": "monster", "name": _mon_name(t, mon), "id": mon.get("Id", "").strip(),
                          "kind": k}
        if k == "quest":
            if not tc_name:
                raise ValueError(f"{_mon_name(t, mon)} has no quest drop")
            notes.append("quest drop: only while the quest (MonStats TCQuestId) is not yet done")
        lvl_kind = k
    cls = d.mon_class.get(id(mon)) if mon is not None else None
    script = cls if (src_kind != "tc" and cls in DEATH_SCRIPTS
                     and d.mon_rows[cls].get("Id", "").strip() == DEATH_SCRIPTS[cls]["id"]) else None
    if not tc_name and script is None:
        raise ValueError(f"{info['source']['name']} has no treasure class in {DIFFICULTIES[diff]}")
    tc = d.tc(tc_name) if tc_name else None
    if tc_name and tc is None:
        if script is None:
            raise ValueError(f"treasure class {tc_name!r} is missing from TreasureClassEx.txt")
        notes.append(f"its treasure class {tc_name!r} is not in TreasureClassEx.txt: no normal drop")
    if src_kind == "tc":
        owners = [r.get("Id", "").strip() for c, r in ((c, d.mon_rows[c]) for c in DEATH_SCRIPTS)
                  if r.get("Id", "").strip() == DEATH_SCRIPTS[c]["id"]
                  and any(r.get(f"TreasureClass{k}{sfx}", "").strip() == tc_name for k in range(1, 5))]
        if owners:
            notes.append(f"{tc_name} is a treasure class, not a kill: ask for the monster ({', '.join(owners[:3])}) "
                         f"to count its death script")

    boss = no_upgrade(mon)
    mlvl, lvl_src = None, None
    if monster_level is not None:
        mlvl, lvl_src = monster_level, "given"
    elif mon is not None:
        bonus = LEVEL_BONUS[lvl_kind]
        if diff == 0 or boss:
            mlvl = num(mon.get("Level" + sfx, ""))
            lvl_src = f"MonStats Level{sfx}"
        else:
            if corrupted:
                # 102FC410: PD2 sets the corrupted zone's area level to 85 (the monster's level before bonuses).
                mlvl, lvl_src = CORRUPTED_LEVEL, "the corrupted zone (85)"
            elif arow is not None:
                mlvl, lvl_src = _area_level(arow, diff), f"area {_area_label(t, arow)}"
            elif tier in (1, 2, 3, 4):
                lv = {_area_level(r, diff) for r in d.levels if num(r.get("Id", "")) in MAP_TIERS[tier]}
                if len(lv) == 1:
                    mlvl = lv.pop()
                    lvl_src = f"tier {tier} maps" if tier < 4 else "dungeons"
            elif src_kind == "superunique":
                # Where it stands: the level presets that place it, or its spawn code's preset (D867.1, D880.1).
                homes = _su_homes(d, src, diff)
                if homes:
                    mlvl, lvl_src = _area_level(homes[0], diff), f"area {_area_label(t, homes[0])}"
                    if len(homes) > 1:
                        lo = _area_level(homes[-1], diff)
                        notes.append(f"{info['source']['name']} stands in one of {len(homes)} areas, all of "
                                     f"level {mlvl}" if lo == mlvl else
                                     f"{info['source']['name']} stands in one of {len(homes)} areas (levels "
                                     f"{lo}-{mlvl}); used the highest, pass area to pick one")
            elif src_kind == "monster":
                mid = mon.get("Id", "").strip()
                homes = [r for r in d.levels if _area_level(r, diff) and spawns_from_list(r)   # D928.1
                         and any(r.get(f"nmon{i}", "").strip() == mid for i in range(1, 26))]
                if homes:
                    homes.sort(key=lambda r: -_area_level(r, diff))
                    mlvl, lvl_src = _area_level(homes[0], diff), f"area {_area_label(t, homes[0])}"
                    if len(homes) > 1:
                        lo = _area_level(homes[-1], diff)
                        notes.append(f"{mid} spawns in {len(homes)} areas (levels {lo}-{mlvl}); used the "
                                     f"highest, pass area to pick one")
        al_stat = _area_level_stat(d)
        al = mods.get(al_stat, 0) if al_stat is not None else 0
        if mlvl is not None and in_map and al and lvl_src != "given" and not (diff == 0 or boss):
            mlvl += al     # 102FC410: a map's area level is the area's plus its map_glob_arealevel
            lvl_src += f" {al:+d} (map_glob_arealevel)"
        if mlvl is not None and bonus and lvl_src != "given":
            mlvl += bonus
            lvl_src += f" +{bonus} ({lvl_kind})"
    if area is not None and (monster_level is not None or src_kind == "tc" or diff == 0 or boss):
        notes.append("area is not used here")

    # ITEMS_DropTreasureClassById: Nightmare/Hell, not MonStats boss/noRatio: upgrade by level.
    used = tc
    if src_kind != "tc" and moves_up(d, tc, diff, boss):
        if mlvl is None:
            raise ValueError(f"{tc.name} moves up by monster level: give area or monster_level")
        used = d.upgrade(tc, mlvl)
    info["treasure_class"] = used.name if used is not None else None
    if used is not tc:
        info["upgraded_from"] = tc.name
    if target.kind in ("unique", "set") and mlvl is None:
        raise ValueError(f"{target.name} needs the item level, which depends on where "
                         f"{info['source']['name']} is: give area or monster_level")
    info["monster_level"] = mlvl
    if lvl_src:
        info["level_from"] = lvl_src
    info["item"] = {"type": target.kind, "name": target.name}
    if target.code:
        info["item"]["code"] = target.code
        if target.kind != "base":
            info["item"]["base"] = _item_name(t, target.code)

    eff = nodrop_count(players, party)
    # ProjectDiablo.dll 10379A50: the death hook reads pGame+0x90 and counts more than 8 as 1.
    njoined = players if joined is None else joined
    roll_players = njoined if njoined <= 8 else 1
    info["players"] = {"players": players, "party": party, "nodrop_players": eff, "joined": njoined,
                       "pd2_roll_players": roll_players}
    info["mf"] = mf
    hellbovine = mon is not None and mon.get("Id", "").strip().lower() == HELLBOVINE

    calc = _Calc(d, target, mlvl if mlvl is not None else 0, mf, eff, hellbovine)
    p, capped = calc.per_kill(used) if used is not None else (Fraction(0), False)
    kill = src_kind != "tc"
    ds_factor, ds_detail, skip_pd2 = Fraction(1), None, False
    if script is not None:
        ds_factor, ds_detail, skip_pd2 = _death_script(d, t, target, script, diff, uber_difficulty or 0, mlvl, mf,
                                                       eff, hellbovine, p, tier, players, low_life_think)
    # The map context (ProjectDiablo.dll 10376110): map boss sets by class id, skirmish factor.
    boss_set, moved = None, []
    if in_map and kill and cls is not None:
        for k, rows in MAP_BOSSES.items():
            for c, want in rows:
                if c == cls:
                    if d.mon_rows[cls].get("Id", "").strip() == want:
                        boss_set = k
                    else:
                        moved.append(f"map boss class {c} is not {want!r} in this build's MonStats")
    skirmish = mods.get(STAT_SKIRMISH[0], 0) if _stat_ok(d, *STAT_SKIRMISH) else 0
    mult = 2 if in_map and kill and skirmish > 0 and boss_set is None else 1
    # PD2's own per-kill roll (a monster kill only), independent of the treasure class drop.
    roll_p, roll = Fraction(0), None
    if target.kind == "base" and kill and not skip_pd2:
        roll_p, roll = _pd2_roll(d, target.code, diff, roll_players, mon, arow, corrupted, mult)
    miss = (1 - p) * (1 - roll_p)
    rolls: list = []          # the hook's other item rolls for this item
    full: list = []           # extra full drops (10384440 -> MONSTERMODE_DropTreasure)
    moddrops: list = []       # extra treasure class drops of map modifiers and ears
    if target.kind == "base" and kill and not skip_pd2:
        code = target.code
        if in_map and tier in UBER_KEYS and code == UBER_KEYS[tier][0]:
            rolls.append(_row_roll(d, UBER_KEYS[tier][1], UBER_KEYS[tier][2], roll_players, mult,
                                   f"Uber Ancients key, tier {tier} maps"))
        if in_map and code in UNIQUE_MAP_CODES:
            rolls.append(_unique_map_roll(d, boss_set, roll_players, mult))
        for c, n in MAP_BOSS_ITEMS.get(boss_set, ()):
            if c == code:
                rolls.append((Fraction(1, n), {"roll": "map boss item", "one_in": n, "counted": True}))
        if corrupted and code in T1_MAP_CODES.values():
            rolls.append(_row_roll(d, CORRUPTED_T1_ROW[0], CORRUPTED_T1_ROW[1], roll_players, mult,
                                   "corrupted zone T1 map (one of 10)", Fraction(1, len(T1_MAP_CODES))))
    if target.kind == "unique" and kill and not skip_pd2 and in_map and target.code in UNIQUE_MAP_CODES:
        # The roll makes the map from its case's fixed row (D1506.1): a unique target that is that row takes it.
        case = UNIQUE_MAP_CODES.index(target.code)
        row = UNIQUE_MAP_ROWS[case]
        if target.row == row and d.unique_rows[row].get("code", "").strip() == target.code:
            rolls.append(_unique_map_roll(d, boss_set, roll_players, mult))
    for rp, _ in rolls:
        miss *= 1 - rp
    delayed = None
    if in_map and kill and boss_set in DUNGEON_BOSS_DELAYED and not skip_pd2:
        # The boss is the drop's player unit, so no one's party: NoDrop counts 1 + (players - 1) // 2.
        dp, delayed = _delayed_drops(d, target, boss_set, mlvl if mlvl is not None else 0,
                                     min(1 + (players - 1) // 2, players))
        miss *= 1 - dp
    if in_map and kill and not skip_pd2:
        # 10379E9B: the extra drops below are for monsters only, minions excepted.
        if skirmish > 0:
            full.append(("map_glob_skirmish_mode" + (" (map boss: 25%)" if boss_set else ""),
                         Fraction(1, 4) if boss_set else Fraction(1)))
        if tier == 4:
            full.append(("dungeon", Fraction(1)))
        if aid in DJINN_AREAS:
            full.append(("Djinn's Domain", Fraction(1)))
        bonus_v = mods.get(STAT_DROPBONUS[0], 0) if _stat_ok(d, *STAT_DROPBONUS) else 0
        if bonus_v > 0:
            full.append((f"map_glob_dropbonus {bonus_v}", Fraction(min(bonus_v, 100), 100)))
        for why, q in full:
            miss *= 1 - q * p
        for sid, sname, ridx, rname in MAP_MOD_DROPS:
            v = mods.get(sid, 0)
            if v <= 0 or not _stat_ok(d, sid, sname):
                continue
            c = Fraction(min(mult * v, 100), 100)
            row = _row(d, ridx, rname)
            if row is None:
                moddrops.append({"stat": sname, "counted": False,
                                 "why": f"TreasureClassEx row {ridx} is not {rname!r} in this build"})
                continue
            rc = _Calc(d, target, mlvl if mlvl is not None else 0, mf, eff, hellbovine)
            pr, _ = rc.per_kill(row)
            miss *= 1 - c * pr
            moddrops.append({"stat": f"{sname} {v}", "treasure_class": rname, "chance": _f(c),
                             "tc_chance": _f(pr)})
    miss *= ds_factor
    info["chance"] = _fmt(1 - miss)

    # --- breakdown ----------------------------------------------------------------------------
    bd: dict = {}
    if roll is not None or rolls or full or moddrops or delayed or ds_detail and ds_detail.get("counted"):
        bd["tc_chance"] = _fmt(p)
    if roll is not None:
        bd["pd2_roll"] = roll
    if rolls:
        bd["pd2_map_rolls"] = [r for _, r in rolls]
    if ds_detail:
        bd["death_script"] = ds_detail
    if in_map and kill and not skip_pd2:
        m = {"tier": tier or None, "rolls_factor": mult}
        if aid is not None:
            m["area"] = _area_label(t, arow)
        if mods_shown:
            m["mods"] = mods_shown
        if boss_set:
            m["map_boss"] = boss_set
        if full:
            m["extra_full_drops"] = [{"why": w, "chance": _f(q)} for w, q in full]
        if moddrops:
            m["modifier_drops"] = moddrops
        if delayed:
            m["delayed_drops"] = delayed
        bd["map"] = m
    if capped:
        notes.append(f"the drop stops after {MAX_ITEMS} items; counted exactly")
    walk = paths or target.kind in ("unique", "set")
    paths, npaths = calc.paths(used, limit) if used is not None and walk else ([], 0)
    if walk:
        bd["paths"] = [{"path": " > ".join(x[1]) if len(x[1]) <= 8 else
                        " > ".join(x[1][:3] + [f"... {len(x[1]) - 6} more"] + x[1][-3:]),
                        "per_pick": _f(x[0])} for x in paths]
        bd["paths_found"] = npaths
        if npaths > len(paths):
            bd["paths_note"] = "per_pick = one pick at each level; only the likeliest are listed"
    if target.kind in ("unique", "set"):
        base_calc = _Calc(d, _Target("base", code=target.code), calc.ilvl, mf, eff, hellbovine)
        bp, _ = base_calc.per_kill(used) if used is not None else (Fraction(0), False)
        bd["base_chance"] = _fmt(bp)
        if paths:
            ctx, forced = paths[0][2], paths[0][3]
            q = calc.quality(target.code, ctx)
            bd["quality_on_likeliest_path"] = {
                "tc_ratios": dict(zip(("unique", "set", "rare", "magic"), ctx)),
                **{k: (_f(v) if isinstance(v, Fraction) else v) for k, v in q.items()}}
            if forced:
                bd["quality_on_likeliest_path"]["forced"] = "unique" if forced[0] == "u" else "set"
        pool = calc.unique_pool(target.code) if target.kind == "unique" else calc.set_pool(target.code)
        w = dict(pool).get(target.row, 0)
        tot = sum(x[1] for x in pool)
        bd["pick_among_" + ("uniques" if target.kind == "unique" else "set_items")] = {
            "weight": w, "of_total": tot, "candidates": len(pool),
            "chance": _f(calc._share(pool, target.row))}
        if target.kind == "unique":
            _dropped_pick(bd["pick_among_uniques"], d, target.code, pool, gone)
        row = (d.unique_rows if target.kind == "unique" else d.set_rows)[target.row]
        if paths and paths[0][3] == ("u", target.row):
            notes.append(f"{target.name} is named by the class: PD2 makes that row directly, with no enabled, "
                         "ladder or level test")
        elif paths and paths[0][3] == ("s", target.row):
            notes.append(f"{target.name} is named by its treasure class: PD2 makes that set item directly, "
                         "with no item level or Cow King test")
        elif target.row not in dict(pool):
            notes.append(f"{target.name} needs item level {num(row.get('lvl', ''))}; this drop is {calc.ilvl}")
        elif not w:
            notes.append(f"{target.name} has rarity 0: PD2 never picks it by rarity"
                         + (" (all candidates are 0, so the last one is taken)" if not tot else
                            "; it comes only from a class that names it"))
    elif target.kind == "base" and mlvl is not None and paths and target.code in d.items:
        q = calc.quality(target.code, paths[0][2])
        if q.get("itemratio") or q.get("note"):
            bd["quality_on_likeliest_path"] = {k: (_f(v) if isinstance(v, Fraction) else v) for k, v in q.items()}
            if gone:
                pool = calc.unique_pool(target.code)
                share = _dropped_pick({}, d, target.code, pool, gone)
                if share:
                    bd["quality_on_likeliest_path"]["unique_becomes_rare"] = _f(q["unique"] * share)
    info["breakdown"] = bd

    # --- assumptions and gaps -----------------------------------------------------------------
    if players > 1:
        notes.append(f"NoDrop uses {eff} players: party + (players - party) // 2")
    if used is None and not tc_name:
        notes.append(f"{info['source']['name']} has no treasure class: only its death script drops")
    elif used is not None and p == 0 and not (npaths if walk else calc.contains(used)) and not roll_p and miss == 1:
        notes.append(f"{target.name} is not in the {used.name} tree at all")
    if target.kind == "unique" and target.dropped:
        notes.append(f"{target.name} already dropped in this game: a unique roll that picks it fails and the item "
                     "becomes rare (3x durability, a rare roll at the same item level, magic only if that fails)"
                     + ("; only a class or script that names the row still makes it" if p else ""))
    elif target.kind == "unique" and gone:
        notes.append("uniques already dropped in this game are still picked by a unique roll, which then fails "
                     "and makes the item rare: the target's own chance is unchanged")
    elif target.kind == "unique":
        notes.append("each unique drops once per game (except quest/nolimit): a unique roll that picks one "
                     "already dropped in the game makes the item rare instead; counted as a game where it has "
                     "not dropped (give dropped to count it)")
    if src_kind == "superunique" and diff > 0 and mlvl is None and not boss:
        notes.append(SU_NO_AREA)
    if corrupted and src_kind == "tc":
        notes.append("corrupted is ignored for a treasure class")
    if in_map and src_kind == "tc":
        notes.append("map rules are ignored for a treasure class (not a kill)")
    notes.extend(moved)
    if in_map and kill:
        if mult > 1:
            notes.append("skirmish map: PD2's per-kill rolls and modifier drops count twice (not for map bosses)")
        idle = [d.stats[k]["Stat"] for k in mods if k not in _rule_stats(d)]
        if idle:
            notes.append("no effect on drops: " + ", ".join(sorted(set(idle))[:6])
                         + ("; the map's MF (map_play_magicbonus) is the player's: put it in mf"
                            if any(x == "map_play_magicbonus" for x in idle) else ""))
        notes.append("map extras are for the killed monster itself; its minions get none (10379E9B)")
        if delayed and delayed.get("counted"):
            notes.append(f"the boss drops {delayed['items']} more items of {delayed['treasure_class']} over the "
                         f"next seconds, 3 at a time, with MF 0 (the boss's own, not yours) and item level "
                         f"{mlvl}")
    if not in_map and kill and cls is not None and cls in _map_boss_classes():
        notes.append(f"{info['source']['name']} is a map boss: give map_tier or its map area to count PD2's "
                     f"map rules")
    for e in (ds_detail or {}).get("counted", ()):
        if "per_call" in e:
            notes.append(f"{e['roll']}: {e['items']} items of {e['treasure_class']}, {e['per_call']} at a time, "
                         f"with MF 0 (no player is behind that drop) and item level {e['item_level']}")
    if cls in DEATH_SCRIPTS and kill and script is None:
        notes.append(f"class {cls} has a death script (ProjectDiablo.dll 10378DF0) but is not "
                     f"{DEATH_SCRIPTS[cls]['id']!r} in this build's MonStats: not counted")
    if script is not None and uber_difficulty is None and any(
            e[0] == "items" and e[4] == "uber" for e in DEATH_SCRIPTS[script]["effects"]):
        notes.append("its death script reads the uber_difficulty of the item that opened the level: 0 assumed")
    if roll and roll.get("counted") and (roll_players > 1 or njoined > 8 or joined is None and players > 1):
        notes.append(f"PD2's own roll counts {roll_players} player(s): the characters that entered the game"
                     + (", assumed = players; in single player it is 1 whatever /players says (joined=1)"
                        if joined is None else "" if njoined <= 8 else "; more than 8 counts as 1"))
    info["notes"] = notes
    info["pd2_rules"] = _pd2_rules(target, src_kind, roll, arow, corrupted, in_map,
                                   boss_set, ds_detail)
    return info


DROPPED_MAX = 64


def _dropped_rows(d: "_Data", dropped) -> frozenset:
    """drop_chance's `dropped` as UniqueItems rows: each a unique item's name or its row number."""
    if dropped is None:
        return frozenset()
    if not isinstance(dropped, (list, tuple)) or len(dropped) > DROPPED_MAX:
        raise ValueError(f"dropped must be a list of at most {DROPPED_MAX} unique items")
    out = set()
    for x in dropped:
        if isinstance(x, int) and not isinstance(x, bool):
            if not 0 <= x < len(d.unique_rows):
                raise ValueError(f"no UniqueItems row {x}")
            out.add(x)
            continue
        if not isinstance(x, str):
            raise ValueError("dropped must list unique item names or rows")
        tg = _resolve_item(d, x)
        if tg.kind != "unique":
            raise ValueError(f"{x!r} is not a unique item")
        out.add(tg.row)
    return frozenset(out)


def _dropped_pick(into: dict, d: "_Data", code: str, pool, gone: frozenset) -> Fraction:
    """Puts in `into` the already-dropped candidates of a unique roll of `code` and the share of that roll that
    makes the item rare instead (D1031.1); returns the share."""
    rows = {i for i in gone if limited(d, code, i)} & set(dict(pool))
    share = dropped_share(pool, rows) if rows else Fraction(0)
    if gone:
        into["already_dropped"] = {"candidates": len(rows), "weight": sum(dict(pool)[i] for i in rows),
                                   "becomes_rare": _f(share)}
    return share


def _pd2_rules(target: _Target, src_kind: str, roll: dict | None, arow: dict | None, corrupted: bool,
               in_map: bool = False, boss_set: str | None = None, script: dict | None = None) -> dict:
    """Which ProjectDiablo.dll rules this answer counts and which it does not (DECISIONS 56, D276.1, D277.1,
    D302.1). `shown`: the counted lines a drop page shows, each {"text": a player's words, "source": the tool's
    words with the code addresses, "rule": the brain entry it was read in} (D1396.1); no death script that drops
    nothing (D860.5)."""
    shown = []

    def show(text, rule, kind):
        shown.append({"text": text, "source": counted[-1], "rule": rule, "kind": kind})

    counted = ["ProjectDiablo.dll checked: picks, NoDrop by players, the 6-item stop, MF and ItemRatio "
               "run the game's own unpatched code; PD2's lower NoDrop is in the table",
               "PD2's stat hooks (D2Common 10973, 10887) leave MF and the monster's player count as the game "
               "has them; MF is the character screen's figure"]
    if target.kind == "unique":
        counted.append("unique pick by rarity as PD2 patches it (a rarity-0 unique is never picked)")
    if roll and roll.get("counted"):
        counted.append(f"PD2's own per-kill roll for this item: 1 in {roll['one_in']}"
                       + (f" ({roll['condition']})" if roll.get("condition") else ""))
        show(f"PD2 also rolls this item on every kill, 1 time in {roll['one_in']:,}"
             + (f" ({roll['condition']})" if roll.get("condition") else "") + ".", "pd2-per-kill-rolls", "roll")
    kill = src_kind != "tc"
    skip = bool(script and script.get("skips_pd2_rules"))
    if in_map and kill and not skip:
        counted.append("PD2's map rules: area level (+map_glob_arealevel), extra full drops (skirmish, dungeons, "
                       "Djinn's Domain, map_glob_dropbonus), modifier and ear drops, map boss items, the "
                       "unique-map and Uber Ancients key rolls, the dungeon bosses' delayed drops (60 / 30 items "
                       "of T4FinalMapBoss / T4MidMapBoss, 3 at a time, MF 0)"
                       + (": this is one" if boss_set in DUNGEON_BOSS_DELAYED else ""))
        if boss_set in DUNGEON_BOSS_DELAYED:
            n, _idx, tc = DUNGEON_BOSS_DELAYED[boss_set]
            show(f"As a dungeon boss it also drops {n} more items of {tc} over the next seconds, {DELAYED_PER_CALL} "
                 "at a time, with 0 magic find.", "dungeon-boss-delayed-drops", "dungeon")
        else:
            show("Counted with the map's own rules: its area level bonus, extra full drops, modifier and ear drops, "
                 "map boss items, and the unique map and Uber Ancients key rolls.",
                 "map-skirmish-and-extra-full-drops", "map")
    if corrupted and kill:
        counted.append("the corrupted zone: area level 85 and its rolls (worldstone shard, Lucion Key B, "
                       "a T1 map 1 in 450)")
        show(f"In the corrupted zone: area level {CORRUPTED_LEVEL}, and every kill also rolls a Worldstone Shard, "
             "Lucion Key B and a Tier 1 map (1 time in 450).", "corrupted-zone-drops", "corrupted")
    not_counted = []
    if not in_map and not skip:
        not_counted.append("map rules (give map_tier or a map area, and map_mods)")
    elif kill:
        not_counted.append("map events")
    if not corrupted and not in_map:
        not_counted.append("corrupted-zone rules (pass corrupted=true)")
    not_counted.append("PD2 game events (event 14: 4-10 worldstone shards from marked monsters)")
    if script:
        counted.append(f"its own death script (ProjectDiablo.dll 10378DF0 -> {script['script']}): {script['does']}")
        if script.get("plain"):
            show(script["plain"], script.get("rule"), "script")
        not_counted.extend(script.get("not_counted", ()))
    if src_kind == "tc":
        not_counted.append("PD2's per-kill rolls (a treasure class is not a kill)")
    return {"counted": counted, "not_counted": not_counted, "shown": shown}
