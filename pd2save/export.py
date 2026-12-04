"""Export a character: the .d2s itself, or the JSON that bug-free-eureka's export page takes.

bug-free-eureka (github.com/exiledagain/bug-free-eureka, export.html, Unlicense) turns a PD2
armory character into a "rip" JSON (its `ConvertExportToRip`) and writes a .d2s from that JSON
(`Rejuvenator` + `SaveFileWriter` in rip2d2s.js / d2s.js). Its text box takes that rip JSON, so
this is the shape built here, field for field as `ConvertExportToRip` builds it:

    {"name": str,
     "stats": [["Level", n], ["Life", "ignored"], ["Mana", "ignored"],
               ["strength", n], ["dexterity", n], ["vitality", n], ["energy", n],
               [<skill name>, points], ...],          # skills with points > 0
     "equipment": [item, ...],                         # worn, body locations 1-10
     "swap": [item, ...],                              # weapon set II, locations 11-12
     "inventory": [item, ...],                         # with "position": {"x", "y"}
     "mercenary": {"stats": ["", ""], "equipment": [item, ...]}}

    item = {"name": str, "type": "<Quality> <base>[ (<sockets>)]", "props": [line, ...],
            "position"?: {"x", "y"}, "sockets"?: [socketed item, ...]}

`Rejuvenator` reads stats by position (3-6 = strength, dexterity, vitality, energy), the class
from the skill names, the quality from the first word of `type` ("Low Quality" = inferior), the
socket count from the digit before `type`'s closing bracket, "(Ethereal) " at the start of
`name`, and the properties from `props` with its PD2 property grammar; socketed items have no
`type` (it sets one from the name) and their `props` are what they add to that item, which it
takes off the parent's own. The property lines are the game's (tooltip.py), worded as the PD2
armory labels them (`stat_lines(armory=True)`), since that is what its property parser reads.

Left out, as the armory leaves them out: belt, cube, personal stash, corpse items, gold. A
mercenary's type is not given (`ConvertExportToRip` gives ["", ""] too).
"""

from __future__ import annotations

from .items import MODE_EQUIPPED, MODE_STORED, PAGE_INVENTORY, Item
from .tables import Tables
from . import tooltip

FORMAT = "bug-free-eureka rip JSON"
QUALITY_WORD = {"inferior": "Low Quality", "normal": "Normal", "superior": "Superior", "magic": "Magic",
                "set": "Set", "rare": "Rare", "unique": "Unique", "crafted": "Crafted",
                "tempered": "Tempered"}
SWAP_LOCATIONS = (11, 12)  # D2 body locations: right / left hand, weapon set II
ATTRIBUTES = ("strength", "dexterity", "vitality", "energy")  # the order Rejuvenator reads


def _bare_name(d: dict) -> str:
    """The item's own name: "Harlequin Crest", not "Harlequin Crest (Shako)"."""
    name, base = d.get("name") or "", d.get("base") or ""
    suffix = f" ({base})"
    if base and name.endswith(suffix) and name != suffix.strip():
        name = name[: -len(suffix)]
    return name


def _socketed(t: Tables, parent: Item, child: Item, level: int | None) -> dict:
    d = child.describe(t, level)
    pdef = t.item(parent.code) if parent.code else None
    code = (child.code or "").strip()
    if code in t.gems and pdef is not None:  # a gem or rune: the mods it gives this item
        stats = tooltip.gem_stats(t, child.code, pdef.gemapplytype, pdef, t.is_type(parent.code, "weap"))
        props = tooltip.stat_lines(t, stats, level, armory=True)
    else:  # a jewel: its own saved stats
        props = _props(t, child, level)
    name = _named(d)
    # Rejuvenator knows a socketed jewel only by "Jewel" in its name (or "Rainbow Facet"); a rare
    # jewel's own name ("Beast Bite") would be read as an unknown base.
    if code == "jew" and "Jewel" not in name and name != "Rainbow Facet":
        name += " Jewel"
    return {"name": name, "props": props}


def _props(t: Tables, it: Item, level: int | None) -> list[str]:
    """The item's property lines as Item.describe draws them, in the armory's wording."""
    return tooltip.stat_lines(t, it.tooltip_stats(t), level, armory=True)


def _named(d: dict) -> str:
    name = _bare_name(d)
    return f"(Ethereal) {name}" if d.get("ethereal") else name


def rip_item(t: Tables, it: Item, level: int | None, inventory: bool = False) -> dict:
    d = it.describe(t, level)
    kind = QUALITY_WORD.get(d.get("quality") or "normal", "Normal")
    typ = f"{kind} {d.get('base') or d.get('name')}"
    sockets = int(d.get("sockets") or 0)
    if sockets > 0:
        typ += f" ({sockets})"
    out: dict = {"name": _named(d), "type": typ}
    if inventory:
        out["position"] = {"x": it.x, "y": it.y}
    out["props"] = _props(t, it, level)
    if sockets > 0:
        out["sockets"] = [_socketed(t, it, c, level) for c in it.children]
    return out


def rip_json(ch, t: Tables) -> tuple[dict, dict]:
    """(rip JSON, what was left out) for a parsed Character."""
    stats_view = ch.stats_view()
    stats: list[list] = [["Level", ch.level], ["Life", "ignored"], ["Mana", "ignored"]]
    stats += [[a, int(stats_view.get(a) or 0)] for a in ATTRIBUTES]
    stats += [[s["name"], s["points"]] for s in ch.skills_view() if s["points"] > 0]
    equipment, swap, inventory = [], [], []
    left = {"belt": 0, "cube": 0, "stash": 0, "corpse": 0, "other": 0}
    for it in ch.items.items:
        if it.mode == MODE_EQUIPPED:
            (swap if it.location in SWAP_LOCATIONS else equipment).append(it)
        elif it.mode == MODE_STORED and it.page == PAGE_INVENTORY:
            inventory.append(it)
        else:
            w = it.describe(t)["where"].split(" ")[0]
            left[w if w in left else "other"] += 1
    # Rejuvenator gives the first swap item the left hand (it pops "SWLARM" first).
    swap.sort(key=lambda it: -it.location)
    merc = list(ch.merc_items.items) if ch.merc_items else []
    left["corpse"] = len(ch.corpses.items) if ch.corpses else 0
    rip = {
        "name": ch.name,
        "stats": stats,
        "equipment": [rip_item(t, it, ch.level) for it in equipment],
        "swap": [rip_item(t, it, ch.level) for it in swap],
        "inventory": [rip_item(t, it, ch.level, inventory=True) for it in inventory],
        "mercenary": {"stats": ["", ""], "equipment": [rip_item(t, it, None) for it in merc
                                                       if it.mode == MODE_EQUIPPED]},
    }
    return rip, {k: v for k, v in left.items() if v}
