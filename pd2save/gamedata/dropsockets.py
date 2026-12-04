"""A normal or superior drop's random sockets: how many, at which chance (D1507.1).

The drop socket roll (D2Game 6FC2EC90, build d966904eb5022c2e; brain entry drop-sockets-only-normal-and-superior):
N = D2Common #11151 (min(Items gemsockets, ItemTypes MaxSock1 / 25 / 40 by item level)), at most 3 / 4 / 6 by
difficulty; SOCKETED of the drops get any; those get (item seed) % N + 1, so 1 to N evenly. Setting the count
(D2Common #10992, 6FD7A480) caps it at the base's cells (width x height, at most 6), so a 1 x 2 orb rolled to 3 gets 2.
The roll also wants the base's hasinv and, for a stackable base, PD2's list of throwing weapons and quivers
(drop-sockets-on-throwing-weapons-and-quivers): every base with gemsockets meets both on this build.
"""

from __future__ import annotations

from fractions import Fraction

from .. import forge
from ..tables import Tables
from .brain_values import VALUES as _BRAIN

_V = _BRAIN["drop-sockets-only-normal-and-superior"]
SOCKETED = Fraction(*_V["socketed_in"])             # 33 in 100
DIFFICULTY_CAP = tuple(_V["difficulty_cap"])        # Normal, Nightmare, Hell
CELL_CAP = _V["cell_cap"]                           # #10992: at most 6 whatever the size


def rolled_max(t: Tables, code: str, ilvl: int) -> int:
    """#11151: min(gemsockets, the type's MaxSock column for the item level), no size cap."""
    d = t.item(code)
    if not d:
        return 0
    row = forge._type_row(t, code)
    col = "MaxSock1" if ilvl <= 25 else "MaxSock25" if ilvl <= 40 else "MaxSock40"
    return max(0, min(forge._i(row.get(col)), d.gemsockets))


def counts(t: Tables, code: str, ilvl: int, diff: int) -> list[tuple[int, Fraction]]:
    """[(sockets, chance)] for 1 socket and up, of a normal or superior drop of `code` at item level `ilvl` in
    difficulty `diff` (0 Normal, 1 Nightmare, 2 Hell); no sockets is 1 minus their sum. [] when it drops with none."""
    d = t.item(code)
    n = min(rolled_max(t, code, ilvl), DIFFICULTY_CAP[diff])
    if not d or n <= 0:
        return []
    cells = min(d.width * d.height, CELL_CAP)
    if cells <= 0:
        return []
    out: dict[int, Fraction] = {}
    for k in range(1, n + 1):
        c = min(k, cells)
        out[c] = out.get(c, Fraction(0)) + SOCKETED / n
    return sorted(out.items())
