"""The ladder-only page (Forge #1095, D1095.1-D1095.3): every row the installed build's tables mark for ladder games
only, and the rows the stock 1.13c tables marked that PD2 makes in every game. Tables and brain entries only.

The columns the game reads as "ladder games only" (D1095.2):
- UniqueItems.txt `ladder`: the unique roll skips such a row unless the game is a ladder game (brain
  treasure-class-unique-and-set-candidates, D2Game 6FC2F550; unique-and-set-row-level-gates-item-level, 6FC2F598).
- SetItems.txt has no such column, and the set roll tests none (unique-and-set-row-level-gates-item-level,
  D2Game 6FC33CA0): no set item can be ladder-only.
- Runes.txt `server`: the stock game's ladder-only runewords (D1024.2; the stock table sets it on 23 rows).
- CubeMain.txt `ladder`: not ladder games in PD2. PD2's transmute uses it as a row class (corruption outcomes,
  their repeats, the map rows) and its candidate rows have no ladder test (pd2-transmute-replaces-stock-cube,
  cube-candidate-rows-pd2-builder; D1067.4), so no recipe is ladder-only.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import reference as ref
from ..tables import Tables
from . import cube as C
from .common import num
from . import dropfinder
from . import items as I
from . import runewords as RW
from . import stock_cube, stock_runes

UNIQUE_RULE = ("UniqueItems.txt ladder: the unique roll skips a row with it set unless the game is a ladder game "
               "(D2Game 6FC2F550, 6FC2F598).")
SET_RULE = "SetItems.txt has no ladder column, and the set roll tests none (D2Game 6FC33CA0): no set item is ladder-only."
RUNEWORD_RULE = "Runes.txt server: the stock game's ladder-only column for runewords."
CUBE_RULE = ("CubeMain.txt ladder: PD2's transmute reads it as a row class (the corruption outcomes, their repeats and "
             "the map rows), not as ladder games, and tests no ladder flag when it picks a recipe: no recipe is "
             "ladder-only.")
ENTRIES = {"uniques": ["treasure-class-unique-and-set-candidates", "unique-and-set-row-level-gates-item-level"],
           "sets": ["unique-and-set-row-level-gates-item-level"],
           "runewords": [],
           "cube": ["pd2-transmute-replaces-stock-cube", "cube-candidate-rows-pd2-builder"]}
CUBE_CLASSES = {1: "corruption outcomes", 2: "transmute again while Worldstone Shards are left",
                3: "corruption outcomes that destroy (rare)", 4: "map rows and the others it tries as any row"}


def _item_pages(t: Tables) -> dict:
    """(kind, row) -> the drop finder slug of a unique (its item page, D854.3)."""
    return {(e["kind"], e["row"]): e["slug"] for e in dropfinder.index(t)["items"]
            if e.get("kind") == "unique" and isinstance(e.get("row"), int)}


def uniques(t: Tables) -> list[dict]:
    """The enabled UniqueItems rows with the ladder column set (the unique roll's own test)."""
    rows = [(idx, r) for idx, r in enumerate(t.uniques)
            if num(r.get("enabled", "")) == 1 and num(r.get("ladder", ""))]
    if not rows:
        return []
    pages = _item_pages(t)
    out = []
    for idx, r in rows:
        code = r.get("code", "").strip()
        d = t.item(code)
        rec = {"name": t.unique_name(idx), "row": idx, "base": t.item_name(code) if d else code,
               "req_level": I.req_level(t, "unique", idx)["req_level"]}   # the game's (D1099.1)
        if ("unique", idx) in pages:
            rec["slug"] = pages[("unique", idx)]
        out.append(rec)
    return out


def sets(t: Tables) -> list[dict]:
    """Set items with a ladder column set: SetItems.txt has none in the stock layout, and the set roll reads none, so
    this is empty unless a later table set adds the column (then it is listed, for the owner to see it came)."""
    out = []
    for idx, r in enumerate(t.sets):
        if num(r.get("ladder", "")):
            out.append({"name": t.set_name(idx), "row": idx})
    return out


def runewords(t: Tables, data: dict | None = None) -> list[dict]:
    """The runewords with a Runes.txt row whose server column is set (the runewords answer's `ladder_only`)."""
    data = data or RW.runewords(t)
    out = []
    for g in data["runewords"]:
        rows = [v["row"] for v in g["versions"] if v.get("ladder_only")]
        if rows:
            out.append({"name": g["name"], "slug": g["slug"], "rows": rows,
                        "all_rows": len(rows) == len(g["versions"])})
    return out


def cube_classes(t: Tables) -> list[dict]:
    """How many enabled CubeMain rows carry each ladder value: PD2's row classes, none of them ladder games."""
    counts: dict[int, int] = {}
    for _row, r in C._all(t):
        lad = num(r.get("ladder", ""))
        if lad and r.get("enabled", "").strip() == "1":
            counts[lad] = counts.get(lad, 0) + 1
    return [{"ladder": k, "rows": counts[k], "what": CUBE_CLASSES.get(k, "PD2's own row class")} for k in sorted(counts)]


def stock_runewords(t: Tables, data: dict | None = None) -> list[dict]:
    """The stock 1.13c Runes.txt rows with server set (stock_runes.ROWS, D1024.2), with the PD2 runeword of the same
    name and whether any PD2 row of it is ladder-only."""
    data = data or RW.runewords(t)
    pd2 = {g["name"]: g for g in data["runewords"]}
    out = []
    for key, (name, _runes, server) in stock_runes.ROWS.items():
        if not num(server):
            continue
        rec: dict = {"name": name, "stock_row": key}
        g = pd2.get(name)
        if g is not None:
            rec["slug"] = g["slug"]
            rec["ladder_only_in_pd2"] = any(v.get("ladder_only") for v in g["versions"])
        out.append(rec)
    out.sort(key=lambda r: r["name"].lower())
    return out


def stock_cube_rows(t: Tables) -> list[dict]:
    """The stock 1.13c CubeMain rows with ladder set (stock_cube.ROWS, D859.3), in the cube tool's words, each with
    PD2's own row that makes the same rune (RW.rune_upgrades) when its output is a rune. A stock row that PD2 keeps
    with these inputs would be on the cube page as stock or changed; on S14 none is."""
    ups = RW.rune_upgrades(t)
    out = []
    for key, r in stock_cube.ROWS.items():
        if not num(r.get("ladder", "")):
            continue
        rec = C._recipe(t, r, 0)
        o = r.get("output", "").strip()
        e: dict = {"inputs": rec.get("inputs", []), "outputs": [x.get("item") or x.get("special") or "" for x in rec.get("outputs", [])],
                   "output_code": o}
        slug = dropfinder.item_slug(t, o) if RW.is_rune(t, o) else None
        if slug:
            e["output_slug"] = slug
        if o in ups:
            e["pd2_rows"] = [{"row": u["row"], "inputs": [f"{i['qty']} x {i['name']}" if i.get("qty", 1) > 1 else i["name"]
                                                        for i in u["inputs"]]} for u in ups[o]]
        e["in_pd2"] = any(ref.stock_key(r2) == key for _row, r2 in C._all(t) if r2.get("enabled", "").strip() == "1")
        out.append(e)
    out.sort(key=lambda e: (0 if e.get("output_slug") else 1, e["output_code"]))
    return out


def page(t: Tables) -> dict:
    data = RW.runewords(t)
    return {
        "uniques": uniques(t), "sets": sets(t), "runewords": runewords(t, data), "cube": [],
        "cube_classes": cube_classes(t),
        "rules": {"uniques": UNIQUE_RULE, "sets": SET_RULE, "runewords": RUNEWORD_RULE, "cube": CUBE_RULE},
        "entries": ENTRIES,
        "stock": {"runewords": stock_runewords(t, data), "cube": stock_cube_rows(t),
                  "source": stock_runes.SOURCE},
    }
