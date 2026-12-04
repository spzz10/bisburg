"""Every champion and unique monster modifier (Forge #1256, D1256.1-D1256.4): the rows of MonUMod.txt, each with its
name, what it changes in each difficulty, where it rolls (a champion type, a unique's modifier), who may not take it,
and the super uniques and bosses that carry it as a fixed modifier.

The numbers are the tables' (MonUMod.txt `constants`, read by row number; DifficultyLevels.txt ChampionDamageBonus;
MonStats.txt, MonStats2.txt, MonType.txt, SuperUniques.txt); what each modifier does with them is the game's code,
read in build d966904eb5022c2e (stock 1.13c D2Game.dll, which PD2 does not patch in any of these functions) and
written in the brain entries named in RULES. The functions that apply them, by MonUMod row (D1256.2):

- every modifier's start runs from the stock table D2Game 6FD2E550 (one function a row), called by the boss setup
  6FC448A0 with flag 1 on the champion, unique or super unique and with flag 0 on each of its minions (6FC41490);
  its callbacks run from the table 6FD2F448 (six a row) through PD2's runner 102E9090;
- 1-4 (name, life, light radius, level) from the list 6FD1CE7C on every one of them: 2 hpmultiply 6FC42FA0,
  4 leveladd 6FC41E80;
- 5 strong 6FC42BC0; 6 fast 6FC42880; 7 curse (no start) its hit callback 6FC44250; 8/27/28 resist, spectral hit,
  stone skin 6FC41BE0 (spectral hit's element: callbacks 6FC42B60 and 6FC43650); 9 fire 6FC42740; 17 lightning
  6FC42600 (bolts 6FC46320, 6FC468C0); 18 cold 6FC42490 (death nova 6FC462D0); 23 poisonhit 6FC42320 (clouds
  6FC45CC0); 25 manahit 6FC421D0; 26 teleport 6FC441B0 (its AI step 6FCBCDE0); 29 multishot (no start) its missile
  callback 6FC45AD0; 30 aura 6FC44CD0 (PD2's 1036F950);
- the champion types: 16 champion 6FC42DA0, 36 ghostly 6FC43850, 37 fanatic 6FC43810, 38 possessed 6FC437C0,
  39 berserk 6FC42D00;
- who may take a row: D2Game 6FC43100 (enabled, version, exclude1-2 through the MonType nest 6FC22790, fPick);
  minions copy the rows whose xfer is set (6FC43060).

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from ..tables import Tables
from .common import DIFFICULTIES, num, text

D = (0, 1, 2)

# The client's name of each unique modifier: D2Client's word table 6FBA9F88, a string id by MonUMod row (read by its
# monster name line 6FACFDD0, which skips a row whose id is 0), here by the string's key. The champion types' names
# are the strings of their own keys (D1256.3).
NAME_KEYS = {5: "uniquextrastrong", 6: "uniqueextrafast", 7: "uniquecursed", 8: "uniquemagicresistance",
             9: "uniquefireenchanted", 17: "monsteruniqueprop2", 18: "monsteruniqueprop1", 24: "monsteruniqueprop8",
             25: "monsteruniqueprop3", 26: "monsteruniqueprop5", 27: "monsteruniqueprop4", 28: "monsteruniqueprop6",
             29: "monsteruniqueprop7", 30: "monsteruniqueprop9",
             16: "Champion", 36: "Ghostly", 37: "Fanatic", 38: "Possessed", 39: "Berserk"}
# A row the client gives no name: the page names it by its MonUMod key, in words.
PLAIN = {1: "Random name", 2: "Extra life", 3: "Light radius", 4: "Extra levels", 23: "Poison Enchanted"}

ALWAYS = (1, 2, 3, 4)   # D2Game 6FD1CE7C: run first on every champion, unique and super unique
GROUPS = (("champion", "Champion types"), ("unique", "Unique monster modifiers"),
          ("always", "Every champion and unique"), ("fixed", "Fixed modifiers of super uniques and bosses"),
          ("other", "Other rows"))
# fPick (6FC43100): what a monster must have to take the row.
FPICK = {1: ("MonStats2 mA1", "monsters with a plain attack (MonStats2 mA1)"),
         3: ("MonStats2 mWL", "monsters that walk (MonStats2 mWL)")}
FPICK_NOT = {2: ("isMelee", "nomultishot")}   # fPick 2: refused for a melee monster or one marked nomultishot
WISP_BASE = "willowisp1"   # MonStats BaseId row 118: Extra Strong's, a champion's and Berserk's damage halved
ELEMENTS = {9: "fire", 17: "lightning", 18: "cold", 23: "poison", 25: "mana burn"}
SPECTRAL = ("fire", "lightning", "magic", "cold", "poison")   # 6FD1CE00, picked by the seed % 5
# PD2's fixed modifiers of the six uber bosses (brain uber-bosses-fixed-monster-mods: PD2's 10374690): every one
# gets 6 fast, Uber Mephisto (MonStats class 704) also 30 aura, Lilith (707) 29 multishot; by class 704-709.
UBER_MODS = {704: (6, 30), 705: (6,), 706: (6,), 707: (6, 29), 708: (6,), 709: (6,)}
LIGHT = "monster-mod-light-radius-client-light-of-radius-7"
# The brain entries a row's text rests on (the page links those the profile's Game rules page shows).
RULES = {
    "all": ("unique-monster-mod-roll-counts-and-picks", "monster-mod-may-take-test-and-minion-copies"),
    1: ("superunique-boss-and-champion-modifier-rules",),
    2: ("champion-and-unique-life-from-monumod-constants",),
    3: ("superunique-boss-and-champion-modifier-rules", LIGHT),
    4: ("unique-and-champion-monster-level-bonus",),
    5: ("monster-mods-strong-fast-curse-teleport-multishot",),
    6: ("monster-mods-strong-fast-curse-teleport-multishot",),
    7: ("monster-mods-strong-fast-curse-teleport-multishot", "cursed-monster-casts-mon-amplify-damage"),
    8: ("unique-monster-mods-raise-resistances",),
    9: ("monster-mods-elemental-enchants", "unique-monster-mods-raise-resistances",
        "fire-enchanted-death-explosion-nightmare-third"),
    16: ("champion-types-champion-ghostly-fanatic-possessed-berserk", "unique-and-champion-monster-level-bonus"),
    17: ("monster-mods-elemental-enchants", "unique-monster-mods-raise-resistances",
         "monster-unique-mod-callbacks-ten-slots-damaged-once-a-frame"),
    18: ("monster-mods-elemental-enchants", "unique-monster-mods-raise-resistances"),
    23: ("monster-mods-elemental-enchants", "unique-monster-mods-raise-resistances"),
    25: ("mana-burn-mana-drain-stats-in-halves", "unique-monster-mods-raise-resistances"),
    26: ("monster-mods-strong-fast-curse-teleport-multishot",),
    27: ("monster-mods-elemental-enchants", "unique-monster-mods-raise-resistances"),
    28: ("unique-monster-mods-raise-resistances",),
    29: ("monster-mods-strong-fast-curse-teleport-multishot",),
    30: ("aura-enchanted-pd2-monster-auras",),
    36: ("champion-types-champion-ghostly-fanatic-possessed-berserk", "ghostly-champion-sets-damage-resist-80"),
    37: ("champion-types-champion-ghostly-fanatic-possessed-berserk",),
    38: ("champion-types-champion-ghostly-fanatic-possessed-berserk",),
    39: ("champion-types-champion-ghostly-fanatic-possessed-berserk", "unique-and-champion-monster-level-bonus"),
}
# The rows the code gives by itself (D1259.1, D1263.1): what each does is the words of these brain entries, which the
# page shows (it holds their rule texts; pd2save runs without the brain). Per row, the entries whose rule speaks of
# it, each with `follow`: True when a sentence of that rule naming no row goes on about the row named before it.
FIXED_ROWS = "monster-mod-fixed-rows-who-gets-them"
CALLBACKS = "monster-mod-callbacks-on-mode-change-and-event-7"
CLOUDS = "monster-mods-death-clouds-bolts-and-blasts"
SUICIDE = "monster-mods-suicide-blast-revive-shatter-worms-wake"
SWEEP = "monster-mods-boss-death-sweep-killself-partydead"
TRAPS = "trap-monsters-level-and-damage-from-mod-14"
HIREABLE = "merc-one-handed-weapon-counts-twice-hireable-mod-19"
TEXT_FROM = {
    0: ((FIXED_ROWS, False),),
    **{i: ((CLOUDS, True), (CALLBACKS, False)) for i in (10, 20, 31)},
    **{i: ((CLOUDS, True),) for i in (32, 42)},
    **{i: ((SWEEP, True),) for i in (11, 12, 13, 15, 21, 22)},
    14: ((TRAPS, True),),
    19: ((HIREABLE, True),),
    33: ((SUICIDE, True), (CALLBACKS, False)),
    **{i: ((SUICIDE, True),) for i in (34, 35, 40, 41)},
}
for _i, _from in TEXT_FROM.items():   # the page links the entries it quotes, and who gets the row
    RULES.setdefault(_i, tuple(dict.fromkeys([e for e, _f in _from] + [FIXED_ROWS])))
NOTES = (
    "A champion pack's leader rolls one champion type and no unique modifier; the 1 to 3 others of its pack are "
    "plain Champions. A unique rolls 1 modifier in Normal, 2 in Nightmare and 3 in Hell; a super unique gets its own "
    "fixed ones and then 1 more in Nightmare and 2 in Hell. Each pick is weighted by the row's weight for the "
    "difficulty, among the rows the monster may take and does not have yet.",
    "Unique: the unique monster itself. Minions: its pack, which runs every modifier the unique has with the "
    "minion numbers, and copies the rows marked “minions copy it” for what the modifier does on a hit, on death "
    "or with a missile; most of those effects still act only on the unique itself. A champion has no minions.",
    "Damage and to-hit bonuses are times DifficultyLevels.txt ChampionDamageBonus / 100 (Normal, Nightmare, Hell). "
    "Elemental damage is a share of the monster's own MonLvl.txt damage at its level (L-DM, the expansion column).",
    "Every champion, unique and super unique also gets the four rows under “Every champion and unique”.",
    "No curse can be put on a Possessed champion, nor on any monster whose MonStats2.txt row has no walk mode "
    "(mWL): every curse goes through one check that refuses them.",
)
GAPS = (
    "How often each modifier's attack or effect lands in a fight (the boss's AI) is not counted.",
)


# ---- table access -------------------------------------------------------------

def _rows(t: Tables) -> list[dict]:
    return t.extra("MonUMod.txt")


def constants(t: Tables) -> list[int]:
    """MonUMod.txt `constants`, by row number in file order (as the game's 6FC41FB0 reads them)."""
    return [num(r.get("constants", "")) for r in _rows(t)]


def champion_bonus(t: Tables) -> list[int]:
    """DifficultyLevels.txt ChampionDamageBonus per difficulty (the record's +0x34, read by 6FC42C83 and 6FC42E99)."""
    rows = t.extra("DifficultyLevels.txt")
    return [num(rows[d].get("ChampionDamageBonus", "")) if d < len(rows) else 100 for d in D]


def _c(cs: list[int], i: int) -> int:
    return cs[i] if 0 <= i < len(cs) else 0


def _monstats(t: Tables) -> list[dict]:
    return [r for r in t.extra("MonStats.txt") if r.get("Id", "").strip()]


def _mon_name(t: Tables, r: dict) -> str:
    return text(t, r.get("NameStr", "")) or r.get("Id", "").strip()


def _montype_rows(t: Tables) -> dict[str, dict]:
    return {r.get("type", "").strip().lower(): r for r in t.montypes if r.get("type", "").strip()}


def _type_in(t: Tables, mtype: str, want: str, seen: frozenset = frozenset()) -> bool:
    """MonType `mtype` is `want` or has it in its equiv chain (D2Game 6FC22790's nest test)."""
    mtype, want = mtype.strip().lower(), want.strip().lower()
    if not mtype or mtype in seen:
        return False
    if mtype == want:
        return True
    r = _montype_rows(t).get(mtype) or {}
    return any(_type_in(t, r.get(f"equiv{i}", ""), want, seen | {mtype}) for i in (1, 2, 3))


def _flag(r: dict, col: str) -> bool:
    return num(r.get(col, "")) != 0


def _mon2(t: Tables) -> dict[str, dict]:
    return {r.get("Id", "").strip().lower(): r for r in t.extra("MonStats2.txt") if r.get("Id", "").strip()}


def _spawning(t: Tables) -> list[dict]:
    """The enabled MonStats rows, for the counts of who may not take a row."""
    return [r for r in _monstats(t) if _flag(r, "enabled")]


def refused(t: Tables, row: dict) -> list[dict]:
    """The enabled MonStats rows the may-take test (6FC43100) refuses for this MonUMod row, by exclude1/exclude2 (a
    MonType and its nest) and fPick; the enabled and version tests are the row's own and are said apart."""
    out, m2 = [], _mon2(t)
    ex = [row.get(c, "").strip() for c in ("exclude1", "exclude2")]
    ex = ex[:ex.index("")] if "" in ex else ex   # the list ends at the first empty one
    fp = num(row.get("fPick", ""))
    for r in _spawning(t):
        if any(_type_in(t, r.get("MonType", ""), e) for e in ex):
            out.append(r)
        elif fp in FPICK:
            col = FPICK[fp][0].split()[-1]
            if not _flag(m2.get(r.get("MonStatsEx", "").strip().lower()) or {}, col):
                out.append(r)
        elif fp in FPICK_NOT and any(_flag(r, c) for c in FPICK_NOT[fp]):
            out.append(r)
    return out


def _wisp_ids(t: Tables) -> list[str]:
    return [r["Id"].strip() for r in _monstats(t) if r.get("BaseId", "").strip().lower() == WISP_BASE]


def _superuniques(t: Tables) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for su in t.extra("SuperUniques.txt"):
        name = text(t, su.get("Name", "")) or su.get("Superunique", "").strip()
        for i in (1, 2, 3):
            m = su.get(f"Mod{i}", "").strip()
            if not m or num(m) == 0:
                break   # the spawn stops at the first empty one (superunique-boss-and-champion-modifier-rules)
            if name and name not in out.setdefault(num(m), []):
                out[num(m)].append(name)
    return out


def _class(t: Tables, r: dict) -> int:
    """The row's class id, as UBER_MODS keys it (the row number without "Expansion", not hcIdx, D1257.1)."""
    return t.monster_class(r)


def _bosses(t: Tables) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for r in t.monster_rows():
        for m in UBER_MODS.get(_class(t, r), ()):
            out.setdefault(m, []).append(_mon_name(t, r))
    return out


def fixed_mods(t: Tables, monster_id: str) -> list[dict]:
    """[{id, name, slug}]: the fixed modifiers PD2 gives the MonStats row `monster_id` (an uber boss), for its boss
    page's link to this page (D1256.4); [] for any other monster."""
    want = str(monster_id).strip().lower()
    keys = {num(r.get("id", ""), pos): r.get("uniquemod", "").strip() for pos, r in enumerate(_rows(t))}
    for r in t.monster_rows():
        if r.get("Id", "").strip().lower() == want:
            return [{"id": m, "name": name(t, m, keys.get(m, "")), "slug": slug(keys.get(m, ""))}
                    for m in UBER_MODS.get(_class(t, r), ()) if keys.get(m)]
    return []



def su_mods(t: Tables, su: dict) -> list[dict]:
    """[{id, name, slug}]: a SuperUniques.txt row's own modifiers, Mod1-3 up to the first empty one (the spawn stops
    there, superunique-boss-and-champion-modifier-rules), for its monster page's links to this page (D1398.3)."""
    keys = {num(r.get("id", ""), pos): r.get("uniquemod", "").strip() for pos, r in enumerate(_rows(t))}
    out = []
    for i in (1, 2, 3):
        m = su.get(f"Mod{i}", "").strip()
        if not m or num(m) == 0:
            break
        key = keys.get(num(m), "")
        out.append({"id": num(m), "name": name(t, num(m), key)} | ({"slug": slug(key)} if key else {}))
    return out

# ---- what each row does --------------------------------------------------------

def _pct(cs: list[int], cdb: list[int], row: int) -> list[int]:
    return [_c(cs, row) * cdb[d] // 100 for d in D]


def _line(s: str, by: list[int] | None = None, unit: str = "", sign: str = "") -> dict:
    out: dict = {"text": s}
    if by is not None:
        out["by"] = [f"{sign}{v}{unit}" for v in by]
    return out


def _element_lines(cs: list[int], what: str) -> list[dict]:
    """The unique's rows 28 + difficulty (lowest) and 31 + difficulty (highest), its minions' 16 and 19 + difficulty
    (the enchanted starts 6FC42740 and the like: 6FC427FD, 6FC42816)."""
    return [{"text": f"Unique: {what}, its MonLvl damage x this % (lowest-highest)",
             "by": [f"{_c(cs, 28 + d)}%-{_c(cs, 31 + d)}%" for d in D]},
            {"text": f"Minions: {what} likewise", "by": [f"{_c(cs, 16 + d)}%-{_c(cs, 19 + d)}%" for d in D]}]


def effects(t: Tables, i: int) -> list[dict]:
    """[{text, by?}]: what MonUMod row `i` changes, `by` its numbers in Normal, Nightmare and Hell (D1256.2)."""
    cs, cdb = constants(t), champion_bonus(t)
    wisps = ", ".join(_wisp_ids(t)[:1]) or WISP_BASE
    if i == 1:
        return [_line("Gives the monster a random name.")]
    if i == 2:
        return [_line("Champion: life", [_c(cs, d + 4) for d in D], "%", "+"),
                _line("Unique and super unique: life", [_c(cs, d + 7) for d in D], "%", "+"),
                _line("Minions of a unique or super unique: life", [_c(cs, d + 1) for d in D], "%", "+"),
                _line("A champion, unique or super unique (not its minions) gets no life regeneration.")]
    if i == 3:
        return [_line("Nothing in the game server. The client gives every champion, unique and super unique a "
                      "light of radius 7 at full brightness around it: a random colour on a champion, its "
                      "MonStats2.txt light-r, light-g and light-b colour on any other.")]
    if i == 4:
        return [_line("Monster level +3 and experience x 5 (a champion then takes 1 level off and 2/5 of the "
                      "experience: +2 levels, x 3 experience; a Berserker keeps +3 and x 5).")]
    if i == 5:
        return [_line("Unique: damage", _pct(cs, cdb, 15), "%", "+"),
                _line("Unique: to-hit", _pct(cs, cdb, 13), "%", "+"),
                _line("Minions: damage", _pct(cs, cdb, 14), "%", "+"),
                _line("Minions: to-hit", _pct(cs, cdb, 12), "%", "+"),
                _line(f"Will-o-wisps (MonStats BaseId {wisps}) get half the damage bonus.")]
    if i == 6:
        return [_line("Movement speed + (2048 / MonStats Velocity - 128)%, at least 10% and at most 100% "
                      "(Velocity 6: +100%, 10: +76%, 16: +10%); minions too. Attack speed does not change.")]
    if i == 7:
        return [_line("Unique only: on 3 of 4 of its successful hits, curses the enemies around it with PD2's Mon "
                      "Amplify Damage (Skills.txt MonAmplifyDamage: physical resistance -50%) at level = monster "
                      "level / 5 + 1, in the area of Amplify Damage at that level (at most 40).")]
    if i == 8:
        return [_line("Cold, fire and lightning resistance +40 each, in that order, each only while below 100; it "
                      "stops at a second immunity, and adds nothing to a monster that already has 2."),
                _line("Rolls in Nightmare and Hell only.")]
    if i in (9, 17, 18, 23):
        el = ELEMENTS[i]
        out = _element_lines(cs, f"adds {el} damage")
        out.append(_line(f"{el.capitalize()} resistance +75 (none for a monster with 2 immunities)."))
        if i == 9:
            out.append(_line("Unique only: explodes in fire when it dies (Nightmare takes 1/3 of the stock damage "
                             "in PD2)."))
        if i == 17:
            out.append(_line("Unique only: fires 8 charged bolts when hit (at most once a game frame and once in 10 "
                             "frames), at level = monster level / 2."))
        if i == 18:
            out.append(_line("Cold length + (5 x level + 100) frames on its hits."))
            out.append(_line("Unique only: a ring of 64 cold missiles when it dies, at level = monster level / 2."))
        if i == 23:
            out.append(_line("Poison length + (10 x level + 300) frames on its hits."))
            out.append(_line("At the start of each of its actions: 8 poison clouds around it at its level "
                             "(its minions too, where they copy it)."))
        return out
    if i == 25:
        return _element_lines(cs, "its hits burn mana") + [
            _line("PD2 keeps 1/128 of the stock mana burned (it stores the stats x 2, stock x 256)."),
            _line("Magic resistance +20 (none for a monster with 2 immunities).")]
    if i == 26:
        return [_line("Unique only: gets the skill MonTeleport (level 1). When the AI uses it (2 in 5 of its turns, "
                      "then 3 in 20): with less than 30% life, or a ranged monster within 10 of its target, it "
                      "teleports to a free spot; with less than 30% life, 1 in 4 times it also heals life equal "
                      "to its level."),
                _line("Every monster AI with a target reaches the teleport step; those with none (Idle and the "
                      "town and helper AIs) never do, and no monster teleports during an uber fight's pause.")]
    if i == 27:
        return [_line("Cold, fire and lightning resistance +20 each, in that order, each only while below 75."),
                {"text": "Unique: at the start of each action, its hits (and its missiles) take one random element "
                         f"of {', '.join(SPECTRAL)}: its MonLvl damage x this % (lowest-highest), the Normal rows "
                         "in every difficulty",
                 "by": [f"{_c(cs, 28)}%-{_c(cs, 31)}%" for _d in D]}]
    if i == 28:
        return [_line("Physical resistance +50 (none for a monster with 2 immunities)."),
                _line("Unique: defense x 2.")]
    if i == 29:
        return [_line("Unique only: each missile it fires becomes 3, the 2 more aimed either side of its target; "
                      "not missiles marked NoMultiShot.")]
    if i == 30:
        return [_line("Unique: one of PD2's eight monster auras (Conviction, Fanaticism, Holy Shock, Holy Freeze, "
                      "Holy Fire, Might, Concentration, Vigor), picked by its name seed, at level = monster level / 7 "
                      "(1 to 13). Lord De Seis always has Fanaticism.")]
    if i == 16:
        return [_line("Damage", _pct(cs, cdb, 11), "%", "+"), _line("To-hit", _pct(cs, cdb, 10), "%", "+"),
                _line("Movement speed +20% (a plain Champion and Possessed)."),
                _line("Level -1 and 2/5 less experience, after the +3 every champion gets."),
                _line(f"Will-o-wisps (MonStats BaseId {wisps}) get half the damage bonus.")]
    if i == 36:
        return [_line("Physical resistance set to 80."),
                {"text": "Adds cold damage, its MonLvl damage x this % (lowest-highest)",
                 "by": [f"{_c(cs, 22 + d)}%-{_c(cs, 25 + d)}%" for d in D]},
                _line("Cold length +150 frames."),
                _line("Then a Champion's damage, to-hit and level, but not its movement speed.")]
    if i == 37:
        return [_line("Defense -70%."),
                _line("Movement speed + (2048 / MonStats Velocity - 128)%, at least 10% and at most 100%."),
                _line("Then a Champion's damage, to-hit and level.")]
    if i == 38:
        return [_line("Life x 2."), _line("Then a Champion's damage, to-hit, movement speed and level."),
                _line("No curse can be put on it.")]
    if i == 39:
        return [_line("Life -75% (a quarter of its life)."),
                _line("Damage", [300 * cdb[d] // 100 for d in D], "%", "+"),
                _line("To-hit", [300 * cdb[d] // 100 for d in D], "%", "+"),
                _line("No Champion level -1: +3 levels, x 5 experience."),
                _line(f"Will-o-wisps (MonStats BaseId {wisps}) get half the damage bonus.")]
    if i == 24:
        return [_line("Switched off in this build's MonUMod.txt (enabled 0), and the super unique spawn skips it: "
                      "never given.")]
    return []


# ---- the rows ------------------------------------------------------------------

def _group(i: int, r: dict, picks: list[int], su: dict, bosses: dict) -> str:
    if i in ALWAYS:
        return "always"
    if any(picks):
        return "champion" if _flag(r, "champion") else "unique"
    if i in su or i in bosses:
        return "fixed"
    return "other"


def slug(key: str) -> str:
    return "mod-" + key.strip().lower().replace("_", "-")


def name(t: Tables, i: int, key: str) -> str:
    k = NAME_KEYS.get(i)
    s = text(t, k) if k else ""
    if s and s != k:
        return s
    if i in PLAIN:
        return PLAIN[i]
    return (k if k and k[0].isupper() else "") or key.replace("_", " ").capitalize()


def table(t: Tables) -> dict:
    """Every MonUMod.txt row (D1256.1): its group, name, picks, who may not take it, effects and carriers."""
    su, bosses = _superuniques(t), _bosses(t)
    mods = []
    for pos, r in enumerate(_rows(t)):
        key = r.get("uniquemod", "").strip()
        if not key:
            continue
        i = num(r.get("id", ""), pos)
        champ = _flag(r, "champion")
        cols = ("cpick", "cpick (N)", "cpick (H)") if champ else ("upick", "upick (N)", "upick (H)")
        picks = [num(r.get(c, "")) for c in cols]
        enabled = _flag(r, "enabled")
        if not enabled:
            picks = [0, 0, 0]
        g = _group(i, r, picks, su, bosses)
        e: dict = {"id": i, "key": key, "slug": slug(key), "name": name(t, i, key), "group": g, "enabled": enabled,
                   "expansion_only": num(r.get("version", "")) >= 100, "minions_copy": _flag(r, "xfer"),
                   "picks": picks, "effects": effects(t, i),
                   "rules": list(RULES.get(i, ()))}
        if not e["effects"] and i in TEXT_FROM:
            e["effects_from"] = [{"rule": rid, "follow": f} for rid, f in TEXT_FROM[i]]
        if g in ("champion", "unique"):
            ex = [r.get(c, "").strip() for c in ("exclude1", "exclude2") if r.get(c, "").strip()]
            fp = num(r.get("fPick", ""))
            refs = refused(t, r)
            e["refused"] = {"types": ex, "fpick": fp, "count": len(refs),
                            "monsters": sorted({_mon_name(t, m) for m in refs})}
            if fp in FPICK:
                e["refused"]["rule"] = f"Only {FPICK[fp][1]}."
            elif fp in FPICK_NOT:
                e["refused"]["rule"] = "Not melee monsters (MonStats isMelee) or monsters marked nomultishot."
            if ex:
                e["refused"]["rule"] = (e["refused"].get("rule", "") + " " if e["refused"].get("rule") else "") + \
                    "Not monsters of type " + " or ".join(ex) + " (MonType.txt and the types under it)."
        if i in su:
            e["superuniques"] = su[i]
        if i in bosses:
            e["bosses"] = bosses[i]
        mods.append(e)
    tot = {g: [sum(m["picks"][d] for m in mods if m["group"] == g) for d in D] for g in ("champion", "unique")}
    for m in mods:
        if m["group"] in tot:
            m["totals"] = tot[m["group"]]
    counts = {"rows": len(mods), "enabled": sum(m["enabled"] for m in mods),
              **{g: sum(m["group"] == g for m in mods) for g, _n in GROUPS}}
    return {"mods": mods, "groups": [list(g) for g in GROUPS], "counts": counts, "difficulties": list(DIFFICULTIES),
            "champion_bonus": champion_bonus(t), "notes": list(NOTES), "gaps": list(GAPS),
            "rules_all": list(RULES["all"])}
