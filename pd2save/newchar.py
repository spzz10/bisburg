"""An empty character of a chosen class and level, with the quests, waypoints and difficulty a character of
that level would plausibly have (Forge card #934, D934.1, D934.2).

The rule: an act of a difficulty counts as done when the character's level has reached the area level of the
act boss's area in that difficulty (Levels.txt MonLvl1Ex-3Ex, the expansion's columns, as
`pd2save/gamedata/monsters.py` reads them: D2Common DATATBLS_GetMonsterLevelInArea), acts in order, and a
difficulty is reached only once every act of the one before it is done. So the numbers move with the tables:
on S14 Nightmare opens at 43 (Normal's Worldstone Chamber), Hell at 66, and Hell is finished at 85.

It is a guess about how people play, not a game rule: the page says so, and Progress changes it. The done
quests' rewards (skill and stat points, the Golden Bird's life, Anya's resistances) are added as the game leaves
them, by d2s.set_quests, the same path as Progress's own quest switches.
"""

from __future__ import annotations

from .d2s import ACTS, DIFFICULTIES, Character
from .gamedata.common import num
from .tables import Tables

# The Levels.txt Id of each act boss's area: Catacombs Level 4 (Andariel), Duriel's Lair, Durance of Hate
# Level 3 (Mephisto), Chaos Sanctuary (Diablo), the Worldstone Chamber (Baal). Row keys, like a MonStats Id;
# the levels themselves are read from the table. test_newchar checks each row is in its act.
BOSS_AREAS = (37, 73, 102, 108, 132)


def boss_levels(t: Tables) -> list[list[int]]:
    """[difficulty][act] -> the area level of that act boss's area."""
    rows = {num(r.get("Id", "")): r for r in t.extra("Levels.txt")}
    out = []
    for d in range(len(DIFFICULTIES)):
        lv = []
        for a, lid in enumerate(BOSS_AREAS):
            r = rows.get(lid)
            if r is None or num(r.get("Act", "")) != a:
                raise ValueError(f"Levels.txt row {lid} is not act {a + 1}'s boss area")
            lv.append(num(r.get(f"MonLvl{d + 1}Ex", "")))
        out.append(lv)
    return out


def plan(t: Tables, level: int) -> list[int]:
    """Acts done per difficulty (0-5 each) for a character of `level`."""
    done = []
    for d, lv in enumerate(boss_levels(t)):
        if d and done[-1] < len(ACTS):
            done.append(0)
            continue
        k = 0
        while k < len(lv) and lv[k] <= level:
            k += 1
        done.append(k)
    return done


def apply(ch: Character, done: list[int]) -> None:
    """Write the plan: the quests of each done act, its waypoints, the next act's town, the title byte."""
    wps = ch.tables.waypoints                      # (number, act index, name), from Levels.txt
    for d, k in enumerate(done):
        if d and done[d - 1] < len(ACTS):
            break
        if k:
            ch.set_quests(d, list(range(k)), True)
        on = [no for no, act, _ in wps if act < k]
        towns = [min((no for no, act, _ in wps if act == k), default=None)] if k < len(ACTS) else []
        ch.set_waypoints(d, on + [n for n in towns if n is not None], True)
    reached = max(d for d in range(len(done)) if d == 0 or done[d - 1] >= len(ACTS))
    step = 5 if ch.expansion else 4
    # the title byte counts finished difficulties (d2s.set_progress); a finished Hell is 3 steps
    finished = reached + (1 if done[reached] >= len(ACTS) else 0)
    ch.progression = max(ch.progression, finished * step)


def describe(done: list[int]) -> dict:
    """What the page says about the plan."""
    reached = max(d for d in range(len(done)) if d == 0 or done[d - 1] >= len(ACTS))
    return {"acts_done": {DIFFICULTIES[d]: done[d] for d in range(len(done))},
            "difficulty": DIFFICULTIES[reached],
            "finished": done[reached] >= len(ACTS) and reached == len(DIFFICULTIES) - 1}
