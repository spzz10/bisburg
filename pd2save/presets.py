"""Where each super unique stands, from the game's level preset (DS1) files (card #867, D867.1).

SuperUniques.txt has no area column: a super unique stands where a level preset file places it. A DS1 lists
its monster presets as rows of its act's MonPreset.txt section (D2Common's DS1 loader, act from the file); the
row's Place is linked to a SuperUniques name first, then a MonStats Id, then a MonPlace code (D2Common's
MonPreset Place linker). A LvlPrest.txt row with a LevelId is that whole level (or its fixed room); a row
without one is a piece the level builder places in the levels its code names, read in D2Common 1.13c and
kept in PLACED_IN. The two together give each super unique its areas, and so its Nightmare and Hell level.
The super uniques the game's code spawns (the seal bosses, the Ancients, Nihlathak, Baal's waves) stand where
the preset unit their spawn code starts from stands (CODE_SPAWNS, card #880, D880.1), found the same way.
The MonStats bosses are read the same way (card #1347, D1347.1-D1347.3): a Place that is a boss's MonStats Id
(and no SuperUniques key), a MonPlace code the preset spawn turns into a boss (MONPLACE_SPAWNS), or the preset
unit a boss's spawn code starts from (BOSS_CODE_SPAWNS).

`python3 -m pd2save.presets --game <Diablo II folder>` reads the install's MPQs and prints
pd2save/gamedata/superunique_areas.py; run it on the save host (the save host) when a build changes the presets.
Pure standard library, read-only: it never writes into the game folder.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import ds1

# LvlPrest Def -> the Levels.txt Ids whose builder places that piece, for rows with LevelId 0 (D867.2).
# D2Common 1.13c (sha 59fa5928...06e10), build d966904eb5022c2e; the addresses are in D867.2 and the brain
# entry superunique-areas-from-level-presets. Only the pieces whose DS1 holds a super unique, a MonStats boss
# (D1347.1, entry boss-areas-from-level-presets) or a code spawn's anchor, are listed.
def _rows(first: int, last: int, levels: tuple) -> dict:
    return {d: levels for d in range(first, last + 1)}


PLACED_IN: dict[int, tuple[int, ...]] = {
    # Act I outdoors, the special-preset switch 6FDCF180 (Bishibosh, Cow King, Rakanishu, Treehead; Blood Raven's
    # graveyard 108 in Burial Grounds 17, case 6 at 6FDCF2DA, stamped at a fixed cell by 6FD92A70, D1347.1)
    44: (3,), 50: (39,), 160: (4,), 161: (5,), 108: (17,),
    # Act I mazes: cave 6FD61B30 (Den of Evil 8, Cave Level 1 9), crypt 6FD61A70 (Crypt 18), barracks 6FD60EB0
    # (Barracks 28), jail 6FD619B0 (Jail Level 2 30)
    **_rows(95, 98, (8,)), **_rows(99, 102, (9,)), **_rows(147, 150, (18,)), **_rows(202, 205, (28,)),
    **_rows(252, 255, (30,)),
    # Act II: sewers 6FD616B0 (Sewers Level 3 49); Basement SE's File4 (Fire Eye) only by the file index 3
    # that 6FD5E490 forces on Palace Cellar Level 3 54 (its Files is 2, so no random pick reaches it); tombs
    # 6FD614C0 (Halls of the Dead 3 60, Stony Tomb 2 59, the boss tomb: one of Tal Rasha's 66-72 that is not
    # the true one, 6FD7E3E0); Claw Viper Temple 2 61 (6FD61BF0); Maggot Lair 3 64 (6FD61430); Far Oasis 43 and
    # Lost City 44 (6FDD5E20)
    **_rows(341, 344, (49,)), 359: (54,), **_rows(456, 459, (60,)), **_rows(464, 467, (59,)),
    **_rows(468, 471, (66, 67, 68, 69, 70, 71, 72)), 480: (61,), 509: (64,), 396: (43,), 413: (44,),
    # the Arcane Sanctuary 74 (level type 19 of the maze dispatcher, 6FD613E0): one of the four Summoner pieces
    # 525-528 by the level seed, from the table 6FDE6438, put on its arm piece by 6FD606B0 (D1347.1)
    **_rows(525, 528, (74,)),
    # Act III: Flayer Jungle 78 (6FDD54C0), Travincal 83 (6FDD4DA0), Spider Cavern 85 (6FD5E490), Kurast
    # Sewers Level 1 92 (6FD61320)
    574: (78,), 654: (83,), 663: (85,), **_rows(739, 742, (92,)),
    # Act IV: Plains of Despair 105 places Izual's mesa 822 (6FDD6040, its compare with 105 at 6FDD60D5, D1347.1);
    # River of Flame 107 (6FD60CA0); Chaos Sanctuary 108 places Diablo's entry, arms and heart
    # 857-862 from its grid 6FDE5748 (6FDD5FD0, called for level 108 at 6FDD61C5; D880.2)
    822: (105,), 853: (107,), 854: (107,), **_rows(857, 862, (108,)),
    # Act V outdoors (6FD91CA0): Bloody Foothills' strips 110, Frigid Highlands 111 (to the siege, its exit
    # links, the prisons), Arreat Plateau's way to the caves 112 (6FD916B0)
    871: (110,), 878: (110,), 880: (111,), 909: (111,), 910: (111,), 913: (112,), 914: (112,),
    **_rows(931, 938, (111,)),
    # Act V ice caves: Glacial Trail 115 (6FD60BE0), Frozen River 114 and Icy Cellar 119 (6FD61BF0)
    **_rows(1030, 1033, (115,)), 1038: (114,), 1039: (114,), 1041: (119,),
}
# Not placed by any stock or PD2 code read: 952 (Act 5 - Barricade Snow Unique, Blaze Ripper).

# Super uniques the game's code spawns (D880.1): SuperUniques hcIdx (the index the code names, through
# D2Common's hcIdx -> row table) -> the preset unit the spawn stands at, ("object", Objects.txt Ids) or
# ("monster", MonPreset Places). D2Game 1.13c (sha 24b293b8...14f53); no PD2 patch site on these paths.
SEALS = (392, 393, 394, 395, 396)                       # Objects.txt "Diablo seal" (init function 56)
STATUES = ("ancientstatue1", "ancientstatue2", "ancientstatue3")
CODE_SPAWNS: dict[int, tuple[str, tuple]] = {
    # 6FCDBC00 (the seal's quest event): Infector, De Seis, the Grand Vizier at their seal, through 6FC56820
    36: ("object", SEALS), 37: ("object", SEALS), 38: ("object", SEALS),
    # 6FC7E420 (a statue operated): each Ancient at its statue, a monster preset the DS1 loader turns into
    # Objects 474-476 (D2Common 6FD5B94F)
    43: ("monster", STATUES), 44: ("monster", STATUES), 45: ("monster", STATUES),
    # 6FC7CF70 (object init function 69): Nihlathak at Objects 462, Nihlathak Start Outside Town
    60: ("object", (462,)),
    # 6FCC8430 (AI 134, the throne) casts BaalMonsterSpawn; its missile (server hit 54, 6FC5BC80) spawns
    # the wave's super unique in the room where it lands, below the throne
    **{h: ("monster", ("baalthrone",)) for h in range(61, 66)},
}
# A DS1 object preset id below 150 is a row of D2Common's per-act table 6FDEE2C8 (150 a act), one of 150
# or more is an Objects Id + 150 (the DS1 loader 6FD5B560). The rows that hold an anchor above (PD2 changes
# none of acts IV and V's rows):
OBJECT_PRESETS = {3: {46: 255, 47: 392, 48: 393, 49: 394, 50: 395, 51: 396}, 4: {56: 462}}
OBJECT_PRESETS_PER_ACT = 150


def object_of(act: int, pid: int):
    """The Objects.txt Id a DS1 object preset stands for, or None when it is no anchor's row."""
    if pid >= OBJECT_PRESETS_PER_ACT:
        return pid - OBJECT_PRESETS_PER_ACT
    return OBJECT_PRESETS.get(act, {}).get(pid)


# Levels where the stock room-preset spawn makes no monster preset (D2Game, D867.2): Pandemonium Finale,
# which reuses Tristram's DS1 (Griswold) for its own fight.
NO_MONSTER_PRESETS = frozenset({136})   # D2Game 6FD01430, its compare at 6FD01528

# PD2's map levels place their monsters by their own script (D841.1), out of scope here (D854.2).
MAP_LEVELS = (137, 210, (202, 203, 204, 205, 206))


def _is_map(lid: int) -> bool:
    lo, hi, skip = MAP_LEVELS
    return lo <= lid <= hi and lid not in skip


def _num(s) -> int:
    try:
        return int(str(s).strip())
    except ValueError:
        return 0


def monpreset_acts(monpreset: list[dict]) -> dict[int, list[str]]:
    """MonPreset.txt's Place column per act section (0-based act, as a DS1 stores it)."""
    acts: dict[int, list[str]] = {}
    for r in monpreset:
        a = _num(r.get("Act", ""))
        if a:
            acts.setdefault(a - 1, []).append(r.get("Place", "").strip())
    return acts


def _walk(read, lvlprest: list[dict], missing: list, cache: dict | None = None):
    """(LvlPrest Def, parsed DS1) for every file of every LvlPrest row that the loader maps through MonPreset
    (version 5 and up); a file `read` does not find is added to `missing`."""
    cache = {} if cache is None else cache
    for row in lvlprest:
        d = _num(row.get("Def", ""))
        for i in range(1, 7):
            f = row.get(f"File{i}", "").strip()
            if not f or f == "0":
                continue
            if f not in cache:
                data = read("data\\global\\tiles\\" + f.replace("/", "\\"))
                if data is None and f not in missing:
                    missing.append(f)
                cache[f] = ds1.parse(data) if data is not None else None
            got = cache[f]
            if got is None or got.version <= 4:     # the loader maps through MonPreset from version 5
                continue
            yield d, got


def superunique_presets(read, lvlprest: list[dict], monpreset: list[dict], superuniques: list[dict],
                        code_spawns=None):
    """{SuperUniques key: {LvlPrest Def, ...}} for every DS1 of every LvlPrest row that places a super unique,
    or the preset unit a code-spawned one stands at (code_spawns: default CODE_SPAWNS).

    read(path under data\\global\\tiles) -> bytes or None. Returns (presets, missing files)."""
    acts = monpreset_acts(monpreset)
    keys, by_hc = {}, {}
    for r in superuniques:
        k = r.get("Superunique", "").strip()
        if k and k.lower() != "expansion":
            keys.setdefault(k.lower(), k)
            if str(r.get("hcIdx", "")).strip():
                by_hc.setdefault(_num(r.get("hcIdx", "")), k)
    anchors: dict[tuple, list] = {}       # ("object", Id) or ("monster", place lowercased) -> keys
    for hc, (kind, ids) in (CODE_SPAWNS if code_spawns is None else code_spawns).items():
        if hc in by_hc:
            for i in ids:
                anchors.setdefault((kind, i.lower() if isinstance(i, str) else i), []).append(by_hc[hc])
    out: dict[str, set] = {}
    missing: list = []
    for d, got in _walk(read, lvlprest, missing):
        places = acts.get(got.act, [])
        for p in got.presets:
            if p.type == ds1.MONSTER and 0 <= p.id < len(places):
                place = places[p.id].lower()
                found = ([keys[place]] if place in keys else []) + anchors.get(("monster", place), [])
            elif p.type == ds1.OBJECT and p.id >= 0:
                found = anchors.get(("object", object_of(got.act, p.id)), [])
            else:
                continue
            for key in found:
                out.setdefault(key, set()).add(d)
    return out, missing


# MonPlace codes the stock room-preset spawn turns into a MonStats row (D1347.2): MonPlace code -> MonStats Id.
# D2Game 1.13c 6FC67CF0 (reached from the room-preset spawn 6FD013B0 through PD2's 103A1490): a MonPlace preset
# goes through its switch at 6FC67E80, and place_bloodraven (MonPlace row 5) takes class 267, bloodraven, at
# 6FC67F26, spawned as a plain monster (6FD0F650 -> 6FD0EF10) with no quest or difficulty check.
MONPLACE_SPAWNS: dict[str, str] = {"place_bloodraven": "bloodraven"}
# MonStats bosses the game's code spawns at a preset unit (D1347.3): MonStats Id -> ("object", Objects.txt Ids)
# or ("monster", MonPreset Places), as CODE_SPAWNS. Diablo: the Diablo start point (Objects 255, act IV's object
# preset 46, in Chaos Sanctuary's Heart piece) keeps its GUID (InitFn 55, 6FCDC220); once the seals are open the
# quest timer 6FCDBDC0 spawns class 243 at that object (6FCDA850). D2Game 1.13c; no PD2 site on that path.
BOSS_CODE_SPAWNS: dict[str, tuple[str, tuple]] = {"diablo": ("object", (255,))}


def boss_presets(read, lvlprest: list[dict], monpreset: list[dict], superuniques: list[dict],
                 monstats: list[dict], monplace=None, code_spawns=None):
    """{MonStats Id: {LvlPrest Def, ...}} for every MonStats boss (its `boss` column 1) that a DS1 monster preset
    places by its Id (a Place that is no SuperUniques key, which the linker tries first: D867.1), or by a MonPlace
    code the preset spawn turns into it (monplace: default MONPLACE_SPAWNS), and the bosses whose spawn code starts
    from a preset unit (code_spawns: default BOSS_CODE_SPAWNS). Returns (presets, missing files) as
    superunique_presets does (D1347.1)."""
    monplace = MONPLACE_SPAWNS if monplace is None else monplace
    code_spawns = BOSS_CODE_SPAWNS if code_spawns is None else code_spawns
    acts = monpreset_acts(monpreset)
    su = {r.get("Superunique", "").strip().lower() for r in superuniques} - {""}
    bosses = {r.get("Id", "").strip().lower(): r.get("Id", "").strip() for r in monstats
              if r.get("Id", "").strip() and _num(r.get("boss", ""))}
    by_place = {k.lower(): bosses[v.lower()] for k, v in monplace.items() if v.lower() in bosses}
    anchors: dict[tuple, list] = {}
    for mid, (kind, ids) in code_spawns.items():
        if mid.lower() in bosses:
            for i in ids:
                anchors.setdefault((kind, i.lower() if isinstance(i, str) else i), []).append(bosses[mid.lower()])
    out: dict[str, set] = {}
    missing: list = []
    for d, got in _walk(read, lvlprest, missing):
        places = acts.get(got.act, [])
        for p in got.presets:
            if p.type == ds1.MONSTER and 0 <= p.id < len(places):
                place = places[p.id].lower()
                found = [] if place in su else [bosses[place]] if place in bosses else \
                    [by_place[place]] if place in by_place else []
                found += anchors.get(("monster", place), [])
            elif p.type == ds1.OBJECT and p.id >= 0:
                found = anchors.get(("object", object_of(got.act, p.id)), [])
            else:
                continue
            for key in found:
                out.setdefault(key, set()).add(d)
    return out, missing


def superunique_areas(presets: dict, lvlprest: list[dict], placed_in=None):
    """{SuperUniques key: (Levels Id, ...)} from superunique_presets' answer, and the pieces no table places.
    The same for boss_presets' answer: {MonStats Id: (Levels Id, ...)} (D1347.1)."""
    placed_in = PLACED_IN if placed_in is None else placed_in
    # a preset level takes the first LvlPrest row with its LevelId (D2Common 6FDBC950); a later row of the
    # same level is used by no level builder
    level_of, first = {}, set()
    for r in lvlprest:
        lid = _num(r.get("LevelId", ""))
        level_of[_num(r.get("Def", ""))] = lid if lid and lid not in first else (-1 if lid else 0)
        first.add(lid)
    areas: dict[str, tuple] = {}
    unplaced: dict[str, list] = {}
    for key, defs in sorted(presets.items()):
        got = set()
        for d in sorted(defs):
            lid = level_of.get(d, 0)
            if lid < 0:
                continue
            ids = (lid,) if lid else placed_in.get(d)
            if ids is None:
                unplaced.setdefault(key, []).append(d)
                continue
            got.update(x for x in ids if not _is_map(x) and x not in NO_MONSTER_PRESETS)
        if got:
            areas[key] = tuple(sorted(got))
    return areas, unplaced


def _txt(data: bytes) -> list[dict]:
    lines = data.decode("latin-1").splitlines()
    head = lines[0].split("\t")
    return [dict(zip(head, ln.split("\t"))) for ln in lines[1:] if ln.strip()]


def from_install(game_dir: Path):
    """(presets, areas, unplaced, missing, fingerprint, boss presets, boss areas) read from a PD2 install's MPQs;
    unplaced has the bosses' pieces no level places too."""
    from .mpq import MpqArchive
    from .tables import install_mpqs, tables_fingerprint

    paths = install_mpqs(Path(game_dir))
    fp = tables_fingerprint(paths)
    maps = Path(game_dir) / "ProjectD2" / "pd2maps.mpq"
    order = list(reversed(paths))          # highest priority first
    if maps.exists():
        order.insert(1, maps)              # PD2's map pieces, under pd2data.mpq
    archives = [MpqArchive(p) for p in order]
    try:
        def read(name):
            for a in archives:
                b = a.read_file(name)
                if b is not None:
                    return b
            return None

        def table(name):
            b = read("data\\global\\excel\\" + name)
            if b is None:
                raise FileNotFoundError(name)
            return _txt(b)

        lvlprest, monpreset, sus = table("LvlPrest.txt"), table("MonPreset.txt"), table("SuperUniques.txt")
        presets, missing = superunique_presets(read, lvlprest, monpreset, sus)
        areas, unplaced = superunique_areas(presets, lvlprest)
        bpresets, bmissing = boss_presets(read, lvlprest, monpreset, sus, table("MonStats.txt"))
        bareas, bunplaced = superunique_areas(bpresets, lvlprest)
        return (presets, areas, {**unplaced, **bunplaced}, sorted(set(missing) | set(bmissing)), fp,
                bpresets, bareas)
    finally:
        for a in archives:
            a.close()


def render(presets: dict, areas: dict, fp: str, boss_presets_: dict | None = None,
           boss_areas: dict | None = None) -> str:
    """The generated module pd2save/gamedata/superunique_areas.py."""
    out = ['"""Where each super unique and each placed MonStats boss stands (cards #867 and #1347, D867.1, D1347.1):',
           "from the level preset (DS1) files.", "",
           "Generated by `python3 -m pd2save.presets --game <Diablo II folder>` on the save host: do not edit.",
           "PRESETS: SuperUniques key -> the LvlPrest Defs whose DS1 places it, or holds the preset unit its",
           "spawn code starts from (D880.1). AREAS: SuperUniques key -> the Levels.txt Ids it stands in (map",
           "levels left out, D854.2). BOSS_PRESETS and BOSS_AREAS: the same for the MonStats bosses a DS1 places",
           "by their Id, by a MonPlace code or at their spawn code's preset unit (D1347.1).", '"""', "",
           f"BUILD = {fp!r}", "", "PRESETS = {"]
    out += [f"    {k!r}: {tuple(sorted(v))!r}," for k, v in sorted(presets.items())]
    out += ["}", "", "AREAS = {"]
    out += [f"    {k!r}: {v!r}," for k, v in sorted(areas.items())]
    out += ["}", "", "BOSS_PRESETS = {"]
    out += [f"    {k!r}: {tuple(sorted(v))!r}," for k, v in sorted((boss_presets_ or {}).items())]
    out += ["}", "", "BOSS_AREAS = {"]
    out += [f"    {k!r}: {v!r}," for k, v in sorted((boss_areas or {}).items())]
    out += ["}", ""]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", required=True, help="the Diablo II folder (holds ProjectD2/pd2data.mpq)")
    a = ap.parse_args(argv)
    presets, areas, unplaced, missing, fp, bpresets, bareas = from_install(Path(a.game))
    for key, defs in sorted(unplaced.items()):
        print(f"no level places LvlPrest {defs} of {key}: add it to PLACED_IN", file=sys.stderr)
    for f in missing:
        print(f"missing DS1 {f}", file=sys.stderr)
    sys.stdout.write(render(presets, areas, fp, bpresets, bareas))
    return 0


if __name__ == "__main__":
    sys.exit(main())
