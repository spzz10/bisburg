"""Checks a save must pass before it is written: things the game itself never writes.

Owner 2026-11-21, after a forged item made Itankforbeer fail to load with "bad inventory data":
"we need to validate builds to avoid bad char data error". Every rule here comes from what the
game does, not from what the parser accepts (the parser read that file without complaint):

* `corruptor` is the cube's roll marker; corrupted items the game keeps carry only `corrupted`
  (55 of 55 items in four PD2 armory characters). Such an item broke the load.
* a socketed item holds at most as many items as it has sockets, and each of them is in socket mode;
  a top-level item is never in socket mode.
* desecration (D288.2), from 389 desecrated amulets on pd2.tools ladder characters and the armory
  fixtures: only amulets are desecrated, every one is also corrupted, and it keeps `desecrator` (the
  game does not drop it as it drops `corruptor`); an item carries `desecrator` only with `desecrated`.
  An item with the current done marker (`desecrator` = the corruption rows' `corruptnum`, 1001) holds
  one of the desecration outcomes the installed tables give (forge.desecration_rows); older seasons'
  items (one ladder amulet has `desecrator` 1) are left alone.
* a unique or set item sits on its row's own base or on a higher tier of it that the installed cube
  upgrade recipes reach from there (D308.2): the game only moves a row to another base by those recipes
  (D2MOO PlrTrade.cpp, "useitem" with "exc" / "eli"), never down and never to another family. Only items
  in the current item format are held to it: an older season's row id can name another row here (the
  owner's own S12 shteinburgstein carries a set row that is Wilhelm's Pride now, on a Winged Helm).
* one item per equipment slot (per weapon set). (Grid overlap is not checked: the game itself saves
  potions on cells our grid model counts as taken, e.g. shtein1, untouched since 2025.)
* the belt slots (D444.3): one item per slot, only items whose type is Beltable (ItemTypes.txt), and no
  slot past what the worn belt holds (Belts.txt numboxes; the game keeps a belt on while potions sit in
  its upper rows). Skipped when the tables have no Belts.txt.
* a Season 14 shared stash counter holds at most 9999 (D444.2): the game's deposit stops there.
* a character file is at most 131,072 bytes (D523.2): the game reads no more of a .d2s, and a longer one
  then fails its length and checksum checks and does not load (brain entry d2s-file-loads-up-to-131072-bytes).
"""

from __future__ import annotations

from typing import Iterable

from .bits import get_bits
from .items import (
    EQUIP_SLOTS,
    FLAG_ETHEREAL,
    ITEM_VERSION,
    MODE_BELT,
    MODE_EQUIPPED,
    MODE_SOCKET,
)
from .tables import Tables

NEVER_SAVED = ("corruptor",)  # stats the game drops before it saves an item
# The most of a .d2s the game reads (D2Game 6FC762CB, PD2's 131,072 for the stock 8,192; build d966904eb5022c2e)
MAX_CHARACTER_FILE = 131_072


def file_size_problems(data: bytes) -> list[str]:
    """[] when the game reads the whole character file; else why it would not load it."""
    if len(data) > MAX_CHARACTER_FILE:
        return [
            f"the file would be {len(data):,} bytes and the game reads at most {MAX_CHARACTER_FILE:,}"
        ]
    return []


def _stat_names(it) -> list[str]:
    out = []
    for s in getattr(it, "stats", None) or []:
        name = s.get("stat") if isinstance(s, dict) else getattr(s, "stat", None)
        if name:
            out.append(str(name))
    return out


def _name(it, t: Tables) -> str:
    try:
        return str(it.describe(t, rolls=False).get("name") or it.code)
    except Exception:
        return str(getattr(it, "code", "?")).strip()


class _Name:
    """An item's name in a problem message (`_name`), worked out the first time a message is written with it and
    kept (D982.2): naming an item is most of a tooltip's work, and a character the game would load needs none."""

    __slots__ = ("it", "t", "text")

    def __init__(self, it, t: Tables) -> None:
        self.it, self.t, self.text = it, t, None

    def __str__(self) -> str:
        if self.text is None:
            self.text = _name(self.it, self.t)
        return self.text

    def __format__(self, spec: str) -> str:
        return format(str(self), spec)


def _stat_values(it) -> dict:
    out = {}
    for s in getattr(it, "stats", None) or []:
        name = s.get("stat") if isinstance(s, dict) else getattr(s, "stat", None)
        if name:
            out.setdefault(
                str(name),
                s.get("value") if isinstance(s, dict) else getattr(s, "value", None),
            )
    return out


def _desecration_problems(it, t: Tables, nm: "_Name | str", where: str) -> list[str]:
    from . import (
        forge,
    )  # forge imports armory, which imports items; keep this module light to load

    vals = _stat_values(it)
    out = []
    if "desecrator" in vals and "desecrated" not in vals:
        out.append(f"{nm} ({where}) carries desecrator without desecrated")
    if "desecrated" not in vals:
        return out
    code = str(getattr(it, "code", "") or "").strip()
    if not t.is_type(code, forge.DESECRATION_TYPE):
        out.append(f"{nm} ({where}) is desecrated, but only amulets are")
    if "corrupted" not in vals:
        out.append(f"{nm} ({where}) is desecrated but not corrupted")
    if "desecrator" not in vals:
        out.append(
            f"{nm} ({where}) is desecrated without desecrator, which the game keeps"
        )
    rows = forge.desecration_rows(t)
    done = {
        forge._i(forge._cube(t)[i].get(f"mod {n} min"))
        for i in rows
        for n in range(1, 6)
        if forge._cube(t)[i].get(f"mod {n}", "").strip() == "corruptnum"
    }
    if rows and vals.get("desecrator") in done:
        ids = {forge._corrupt_value(forge._cube(t)[i]) for i in rows}
        if vals["desecrated"] not in ids:
            out.append(
                f"{nm} ({where}) is desecrated with outcome {vals['desecrated']}, which no desecration "
                "gives"
            )
    return out


def _base_problems(it, t: Tables, nm: "_Name | str", where: str) -> list[str]:
    from . import forge

    q = getattr(it, "quality", None)
    code = str(getattr(it, "code", "") or "").strip()
    own = (
        forge.upgraded_from(
            t, q, getattr(it, "unique_id", -1), getattr(it, "set_id", -1), code
        )
        if q in (5, 7)
        else None
    )
    if not own or t.item(own) is None:
        return []
    raw = getattr(it, "raw", None)
    if not raw or get_bits(bytes(raw), 48, 10) not in (
        103,
        ITEM_VERSION,
    ):  # 103: built before D632.2
        return []  # an older season's item: its row id may name another row in these tables
    probe = {
        "code": own,
        "quality": q,
        "sockets": 0,
        "runeword": False,
        "ethereal": bool(getattr(it, "flag", lambda b: False)(FLAG_ETHEREAL)),
        "unique_id": getattr(it, "unique_id", -1),
        "set_id": getattr(it, "set_id", -1),
    }
    try:
        forge.upgrade_steps(t, probe, code)
    except forge.ForgeError as e:
        return [
            f"{nm} ({where}) is on a {code}, which the game does not make from its own {own}: {e}"
        ]
    return []


def _item_problems(it, t: Tables, where: str, inside: bool = False) -> list[str]:
    """`inside`: `it` is socketed in another item, so its socket mode is right and the parent keeps only its
    "carries" and "desecrat" messages; the socket-mode message, and the name it costs, is not made for it."""
    out = []
    nm = _Name(it, t)
    bad = [s for s in _stat_names(it) if s in NEVER_SAVED]
    if bad:
        out.append(
            f"{nm} ({where}) carries {', '.join(bad)}, which the game never saves"
        )
    out += _desecration_problems(it, t, nm, where)
    out += _base_problems(it, t, nm, where)
    kids = list(getattr(it, "children", None) or [])
    socks = int(getattr(it, "sockets", None) or 0)
    if len(kids) > socks:
        out.append(
            f"{nm} ({where}) holds {len(kids)} socketed items in {socks} sockets"
        )
    for c in kids:
        if getattr(c, "mode", MODE_SOCKET) != MODE_SOCKET:
            out.append(f"{_name(c, t)} in {nm} ({where}) is not in socket mode")
        out += [
            p.replace(f"({where})", f"(socketed in {nm})")
            for p in _item_problems(c, t, where, True)
            if "carries" in p or "desecrat" in p
        ]
    if not inside and getattr(it, "mode", None) == MODE_SOCKET:
        out.append(f"{nm} ({where}) is in socket mode but not inside an item")
    return out


def _placement_problems(items: Iterable, t: Tables, where: str) -> list[str]:
    out, slots = [], {}
    for it in items:
        mode = getattr(it, "mode", None)
        if mode == MODE_EQUIPPED:
            key = getattr(it, "location", None)
            if key in slots:
                out.append(
                    f"two items in one equipment slot ({where}): {slots[key]} and {_name(it, t)}"
                )
            slots[key] = _Name(it, t)
    return out


def _belt_problems(items: list, t: Tables) -> list[str]:
    belt = [it for it in items if getattr(it, "mode", None) == MODE_BELT]
    if not belt:
        return []
    worn = next(
        (
            it
            for it in items
            if getattr(it, "mode", None) == MODE_EQUIPPED
            and getattr(it, "location", None) == EQUIP_SLOTS.index("belt")
        ),
        None,
    )
    boxes = t.belt_boxes(worn.code if worn else None)
    out, seen = [], {}
    for it in belt:
        nm, slot = _Name(it, t), getattr(it, "x", 0)
        if slot in seen:
            out.append(f"two items in belt slot {slot}: {seen[slot]} and {nm}")
        seen[slot] = nm
        if not t.beltable(it.code):
            out.append(f"{nm} is in the belt, which takes only potions and scrolls")
        if boxes is not None and slot >= boxes:
            out.append(f"{nm} is in belt slot {slot}, and the belt worn has {boxes}")
    return out


def character_problems(ch, t: Tables) -> list[str]:
    """Everything in a character the game would not have written; [] when it looks like the game's."""
    out = []
    lists = [("character", ch.items.items)]
    if getattr(ch, "merc_items", None) is not None:
        lists.append(("mercenary", ch.merc_items.items))
    for where, items in lists:
        for it in items:
            out += _item_problems(it, t, where)
        out += _placement_problems(items, t, where)
    corpse_lists = getattr(ch, "corpse_lists", None)
    if corpse_lists:
        corpses_to_check = corpse_lists
        check_corpse_slots = True
    else:
        corpses = getattr(ch, "corpses", None)
        corpses_to_check = [corpses.items] if corpses and corpses.items else []
        check_corpse_slots = len(getattr(ch, "corpse_heads", ()) or ()) <= 1
    for citems in corpses_to_check:
        for it in citems:
            out += _item_problems(it, t, "corpse")
        if check_corpse_slots:
            out += _placement_problems(citems, t, "corpse")
    golem_item = getattr(ch, "golem_item", None)
    if golem_item is not None:
        out += _item_problems(golem_item, t, "golem")
    out += _belt_problems(ch.items.items, t)
    return list(dict.fromkeys(out))


def stash_problems(stash, t: Tables) -> list[str]:
    out = []
    for it in getattr(stash, "items", None) and stash.items.items or []:
        out += _item_problems(it, t, "shared stash")
    if getattr(stash, "version", None) == 3:
        top = stash.counter_max()
        out += [
            f"{n} {code} in the stash's counter; the game keeps at most {top}"
            for code, n in stash.currency().items()
            if n > top
        ]
    return list(dict.fromkeys(out))
