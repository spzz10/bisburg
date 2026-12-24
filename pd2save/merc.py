"""The character's mercenary (hireling): what it is, its level, and what it may wear.

Save layout, from the game code (D2MOO D2Game/include/PLAYER/PlrSave2.h, D2MercSaveDataStrc at
0xAF of the save header; PlrSave2.cpp PLRSAVE2_WriteMercData / PLRSAVE2_ReadMercData):

    175 u32 flags    UNITFLAG_ISDEAD (0x10000) when the merc is dead, else 0
    179 u32 seed     0 = no merc (with name and experience 0 the game reads none)
    183 u16 name     index into the type's NameFirst..NameLast strings (the game falls back to the
                     first name when it is past the last)
    185 u16 id       Hireling.txt `Id` (type, act and difficulty in one number)
    187 u32 exp      experience; the level follows from it

The merc's items are a "JM" list right after the "jf" marker. The game reads that list only when it
could create the merc from the header (a known Id), so an Id that is not in Hireling.txt would make
it skip the list and misread the rest of the file: every Id written here is checked first.

Level: a level-L merc has experience Exp/Lvl * L*L*(L+1) (D2Common Monsters.cpp
MONSTERS_GetHirelingExpForNextLevel), it gains none once its level reaches the character's
(SUnitDmg.cpp SUNITDMG_AddExperienceForHireling) and stops one below Experience.txt's MaxLvl.
Its base stats come from the Hireling.txt row for its level (DATATBLS_GetHirelingTxtRecordFromIdAndLevel:
the last row of the Id whose Level is not above it), as MONSTERAI_UpdateMercStatsAndSkills computes them.

Gear: the slots are the ones the game draws on the merc's panel (Inventory.txt "Hireling2", else
"Hireling"). Which items fit which merc is ProjectDiablo.dll code, not a table: the rules below are
PD2's own wiki (wiki.projectdiablo2.com/wiki/Mercenaries, revision 24852 of 2026-11-07), written
with the installed build's ItemTypes.txt codes, on top of the vanilla checks the game still makes
(D2Game PlrMsg.cpp D2GAME_PACKETCALLBACK_Rcv0x61_DropPickupMercItem and D2Common Items.cpp
ITEMS_CheckRequirements): no quest items, identified, not broken, level/strength/dexterity met, and
class-only item types refused unless the act's rule names them.
"""

from __future__ import annotations

import re
import struct

from .items import FLAG_IDENTIFIED, MODE_EQUIPPED, Item
from .tables import CLASS_CODES, CLASSES, Tables, _int

OFF_MERC_FLAGS, OFF_MERC_SEED, OFF_MERC_NAME, OFF_MERC_ID, OFF_MERC_EXP = (
    175,
    179,
    183,
    185,
    187,
)
MERC_DEAD = 0x10000  # D2Common Units.h UNITFLAG_ISDEAD
FLAG_BROKEN = 8  # D2Items.h IFLAG_BROKEN = 0x100
EXPANSION = "100"  # Hireling.txt Version of the rows an expansion game uses

# Body locations (pd2save items.EQUIP_SLOTS) of the Inventory.txt merc panel boxes.
PANEL_BOXES = (
    ("head", 1),
    ("torso", 3),
    ("rArm", 4),
    ("lArm", 5),
    ("belt", 8),
    ("feet", 9),
    ("gloves", 10),
)
SLOT_NAMES = {
    1: "head",
    3: "torso",
    4: "right hand",
    5: "left hand",
    8: "belt",
    9: "feet",
    10: "gloves",
}
RIGHT, LEFT = 4, 5

# Armour every merc wears (PD2 wiki: "All mercenaries can equip helms, chests, gloves, boots, & belts").
ARMOR_SLOTS = {"helm": 1, "tors": 3, "glov": 10, "boot": 9, "belt": 8}
# Per act (Hireling.txt `Act`): weapon types (right hand), left-hand types, whether a two-handed
# weapon may be used, and the class-only item types the act may use anyway. From the PD2 wiki:
#   1 Rogue Scouts: bows (including Amazon bows), crossbows, quivers.
#   2 Desert Guards: polearms, spears, javelins (javelins are 'spea' through ItemTypes Equiv2).
#   3 Iron Wolves: shields, Paladin shields, 1-handed swords, wands, scepters, tipped maces (not clubs/
#     hammers, i.e. ItemTypes 'mace'), Sorceress orbs.
#   4 Ascendants: staves.
#   5 Barbarians: swords, axes, tipped maces/hammers (all maces except clubs), Barbarian helms.
GEAR_RULES = {
    1: {
        "weapon": ("bow", "xbow"),
        "left": ("bowq", "xboq"),
        "two_handed": True,
        "classes": {"ama"},
    },
    2: {"weapon": ("pole", "spea"), "left": (), "two_handed": True, "classes": set()},
    3: {
        "weapon": ("swor", "wand", "scep", "mace", "orb"),
        "left": ("shie", "ashd"),
        "two_handed": False,
        "classes": {"pal", "sor"},
    },
    4: {"weapon": ("staf",), "left": (), "two_handed": True, "classes": set()},
    5: {
        "weapon": ("swor", "axe", "mace", "hamm"),
        "left": (),
        "two_handed": True,
        "classes": {"bar"},
    },
}


class MercError(ValueError):
    """A merc change the rules do not allow (message is shown to the owner)."""


def exp_for_level(exp_per_lvl: int, level: int) -> int:
    return exp_per_lvl * level * level * (level + 1)


def max_merc_level(t: Tables) -> int:
    return t.max_level() - 1  # the game stops merc experience at MaxLvl - 1


# ------------------------------------------------------------------ Hireling.txt
def _rows(t: Tables) -> list[dict[str, str]]:
    return [
        r
        for r in t.hirelings
        if r.get("Version", "").strip() == EXPANSION and r.get("Id", "").strip()
    ]


def types(t: Tables) -> dict[int, dict]:
    """Every merc type the expansion game can load, by Hireling.txt Id, with its rows by level."""
    out: dict[int, dict] = {}
    for r in _rows(t):
        mid = _int(r["Id"], -1)
        if mid < 0:
            continue
        ent = out.get(mid)
        if ent is None:
            hd = r.get("HireDesc", "").strip()
            ent = out[mid] = {
                "id": mid,
                "act": _int(r.get("Act", "")),
                "hireling": r.get("Hireling", "").strip(),
                "subtype": r.get("SubType", "").strip(),
                "difficulty": _int(r.get("Difficulty", "")),
                "class": _int(r.get("Class", "")),
                "exp_per_lvl": _int(r.get("Exp/Lvl", "")),
                "name_first": r.get("NameFirst", "").strip(),
                "name_last": r.get("NameLast", "").strip(),
                "variant": _variant(t, hd, r),
                "rows": [],
            }
        ent["rows"].append(r)
    for (
        ent
    ) in out.values():  # file order is level order; keep it the game's way regardless
        ent["rows"].sort(key=lambda r: _int(r.get("Level", "")))
        ent["hire_level"] = _int(ent["rows"][0].get("Level", ""))
    return out


def _variant(t: Tables, hire_desc: str, r: dict[str, str]) -> str:
    """The game's own label for the merc variant: string MercDesc<HireDesc> ("Fire Arrow (Vigor)"),
    else the row's SubType without its difficulty."""
    for key in ("MercDesc" + hire_desc, "MercDesc" + hire_desc.ljust(4)):
        text = t.strings.get(key)
        if text:
            return text.strip()
    sub = r.get("SubType", "").strip()
    return sub.split("-")[0].strip() or sub


def row_for_level(info: dict, level: int) -> dict[str, str]:
    """D2MOO DATATBLS_GetHirelingTxtRecordFromIdAndLevel: the last row whose Level is not above
    `level`, or the first row when every row is above it."""
    best = None
    for r in info["rows"]:
        if best is not None and _int(r.get("Level", "")) > level:
            break
        best = r
    return best


def level_for_exp(info: dict, exp: int, cap: int) -> int:
    k = info["exp_per_lvl"]
    lvl = 1
    while k > 0 and lvl < cap and exp_for_level(k, lvl + 1) <= exp:
        lvl += 1
    return lvl


def base_stats(info: dict, level: int) -> dict:
    """The merc's own stats at `level`, without items or auras (MONSTERAI_UpdateMercStatsAndSkills).
    Its damage is base_damage."""
    r = row_for_level(info, level)
    ups = level - _int(r.get("Level", ""))
    g = lambda k: _int(r.get(k, ""))  # noqa: E731
    return {
        "life": max(g("HP") + ups * g("HP/Lvl"), 40),
        "defense": max(g("Defense") + ups * g("Def/Lvl"), 0),
        "strength": max(g("Str") + ups * g("Str/Lvl") // 8, 10),
        "dexterity": max(g("Dex") + ups * g("Dex/Lvl") // 8, 10),
        "attack_rating": max(g("AR") + ups * g("AR/Lvl"), 0),
        "resist": max(g("Resist") + ups * g("Resist/Lvl") // 4, 0),
    }


def hire_cost(info: dict, level: int) -> int:
    """The gold a roster merc of `level` costs (brain merc-hire-cost-from-the-hireling-row, D1193.2; D2Common
    MONSTERS_HirelingInit, ordinal 10458, the one function the hire list and the hiring both ask): the Id's hire row
    (its first, lowest Level) Gold x (100 + 15 x (level - that row's Level)) / 100, rounded toward zero, and never
    below Gold. Not the row of the level (row_for_level): the roster counts from the hire row."""
    r = info["rows"][0]
    gold = _int(r.get("Gold", ""))
    v = gold * (100 + 15 * (level - _int(r.get("Level", ""))))
    return max(int(v / 100) if v >= 0 else -((-v) // 100), gold)


def base_damage(info: dict, level: int) -> tuple[int, int]:
    """The merc's own secondary_mindamage and secondary_maxdamage (stats 23-24) at `level`: the stock
    merc stats update 6FC68BA0 (D2Game 6FC68E58, 6FC68E81; PD2 keeps it) sets them to Hireling.txt
    Dmg-Min / Dmg-Max + level-ups x Dmg/Lvl / 8, the min at least 0 and the max at least 1. Every hit
    of the merc counts them (hireable mod 19, D785.2, D791.1)."""
    r = row_for_level(info, level)
    ups = level - _int(r.get("Level", ""))
    g = lambda k: _int(r.get(k, ""))  # noqa: E731
    per = int(ups * g("Dmg/Lvl") / 8)  # cdq / and 7 / sar 3: rounds toward 0
    return max(g("Dmg-Min") + per, 0), max(g("Dmg-Max") + per, 1)


_NAME_TAG = re.compile(
    r"^(?:A\d|Merc)\s+"
)  # the act or "Merc" tag PD2 puts in front of a mercenary copy's Skills.txt name


def _passive_stats(row: dict[str, str]) -> set[str]:
    return {row.get(f"passivestat{n}", "").strip() for n in range(1, 6)} - {""}


def skill_label(t: Tables, sid: int) -> str:
    """The name the merc sheet and the mercenary panel show for one of the mercenary's skills (D377.1,
    D395.1). A class skill keeps `Tables.skill_name`. A skill of no class (PD2's mercenary copies:
    "Merc Fire Arrow", "A3 Merc Meteor", "A4 AmpDmg", "MonWhirlwind") has no name string of its own and is
    shown under the name of the class skill it copies, read from the tables (`Tables.skill_name`, which
    since D426.1 also gives "Amplify Damage" for AmpDmg, D395.2's rule):
    - its Skills.txt `skilldesc` is the description row of exactly one class skill (MonWhirlwind's is
      "whirlwind", the Barbarian's Whirlwind's own row): that skill's name;
    - it has no description row and exactly one class passive (Skills.txt `passive`) gives nothing but
      passive stats this skill also gives ("A3 Mastery Fire": passive_fire_mastery and
      passive_fire_pierce, the Sorceress's Fire Mastery): that passive's name;
    - neither (A4 Mastery: life after each kill and life regeneration, like no class skill): its
      Skills.txt name without the act or "Merc" tag in front (D395.3).
    Display only: the lookups stay on the Skills.txt name."""
    row = t.skills.get(sid) or {}
    if not row or row.get("charclass", "").strip():
        return t.skill_name(sid)
    desc = row.get("skilldesc", "").strip()
    if desc:
        owners = [
            s
            for s, r in t.skills.items()
            if s != sid
            and r.get("charclass", "").strip()
            and r.get("skilldesc", "").strip() == desc
        ]
    else:
        mine = _passive_stats(row)
        owners = [
            s
            for s, r in t.skills.items()
            if r.get("charclass", "").strip()
            and r.get("passive", "").strip() == "1"
            and _passive_stats(r)
            and _passive_stats(r) <= mine
        ]
    if len(owners) == 1:
        return t.skill_name(owners[0])
    name = t.skill_name(sid)
    return _NAME_TAG.sub("", name).strip() or name


def _by_name(t: Tables) -> dict:
    """Skills.txt `skill` -> id (the last row of a name), kept per Tables: read only (D894.3)."""
    if "_merc_by_name" not in t._extra:
        t._extra["_merc_by_name"] = {
            row.get("skill", "").strip(): sid for sid, row in t.skills.items()
        }
    return t._extra["_merc_by_name"]


def skills(t: Tables, info: dict, level: int) -> list[dict]:
    """Skill1-6 and their levels as the game sets them: a skill is given from its Skills.txt
    reqlevel on, at Level<n> + (levels past the row) * LvlPerLvl<n> >> 5, clamped to 0-32;
    the list stops at a skill the game does not know or a Mode of 16 or more."""
    r = row_for_level(info, level)
    ups = level - _int(r.get("Level", ""))
    by_name = _by_name(t)
    out = []
    for n in range(1, 7):
        name = r.get(f"Skill{n}", "").strip()
        sid = by_name.get(name)
        if not name or sid is None or _int(r.get(f"Mode{n}", "")) >= 16:
            break
        if level < _int(t.skills[sid].get("reqlevel", ""), 1):
            continue
        slvl = min(
            max(
                _int(r.get(f"Level{n}", ""))
                + (ups * _int(r.get(f"LvlPerLvl{n}", "")) >> 5),
                0,
            ),
            32,
        )
        if slvl > 0:
            out.append({"id": sid, "name": skill_label(t, sid), "level": slvl})
    return out


def attack_chances(t: Tables, info: dict, level: int) -> dict:
    """How often the merc picks each action (Forge #333, D333.2), from the Hireling.txt row for its
    level, as D2Game AITHINK_SelectHirelingAction rolls it (6FC3C4E0, brain merc-action-roll-from-hireling-
    chances, D707.14): the total starts at DefaultChance; each of Skill1-6 the merc has a level in adds
    Chance<n> + (levels past the row) x ChancePerLvl<n> / 4, a skill with 0 too; an aura-type skill (Skills.txt
    aitype 1) is skipped while its state is on. The roll runs from 0 to the total, both included, so there are
    total + 1 outcomes: DefaultChance for the normal attack, the first counted skill its chance + 1, each later
    one its chance. {"attack": n, "skills": {sid: n}, "other": {sid: n}, "total": outcomes}: `other` holds the
    auras (Skills.txt aura), which the roll makes the active skill and which deal no hit."""
    r = row_for_level(info, level)
    ups = max(level - _int(r.get("Level", "")), 0)
    have = {s["id"] for s in skills(t, info, level)}
    by_name = _by_name(t)
    weights: dict[int, int] = {}
    first = True
    for n in range(1, 7):
        sid = by_name.get(r.get(f"Skill{n}", "").strip())
        if sid is None:
            break
        if sid not in have or _int(t.skills[sid].get("aitype")) == 1:
            continue
        c = (
            _int(r.get(f"Chance{n}", ""))
            + ups * _int(r.get(f"ChancePerLvl{n}", "")) // 4
            + (1 if first else 0)
        )
        first = False
        if c > 0:
            weights[sid] = weights.get(sid, 0) + c
    default = _int(r.get("DefaultChance", ""))
    auras = {
        sid: c
        for sid, c in weights.items()
        if t.skills[sid].get("aura", "").strip() == "1"
    }
    hits = {sid: c for sid, c in weights.items() if sid not in auras}
    return {
        "attack": default,
        "skills": hits,
        "other": auras,
        "total": default + sum(weights.values()),
    }


def names(t: Tables, info: dict) -> list[str] | None:
    return t.string_run(info["name_first"], info["name_last"])


def panel(t: Tables) -> dict | None:
    """The merc's gear boxes as the game draws them (Inventory.txt "Hireling2", the 800x600 panel
    PD2 uses, else "Hireling"), like Tables.equip_layout: game pixels from the top-left box."""
    row = t.inventory_rows.get("Hireling2") or t.inventory_rows.get("Hireling")
    if not row:
        return None
    boxes = {}
    for col, loc in PANEL_BOXES:
        left, top = (
            _int(row.get(col + "Left", ""), -1),
            _int(row.get(col + "Top", ""), -1),
        )
        w, h = _int(row.get(col + "Width", "")), _int(row.get(col + "Height", ""))
        if left >= 0 and top >= 0 and w > 0 and h > 0:
            boxes[SLOT_NAMES[loc]] = [left, top, w, h]
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes.values()), min(b[1] for b in boxes.values())
    for b in boxes.values():
        b[0] -= x0
        b[1] -= y0
    return {
        "slots": boxes,
        "width": max(b[0] + b[2] for b in boxes.values()),
        "height": max(b[1] + b[3] for b in boxes.values()),
        "cell": [
            _int(row.get("gridBoxWidth", ""), 29),
            _int(row.get("gridBoxHeight", ""), 29),
        ],
    }


def slot_locations(t: Tables) -> set[int]:
    p = panel(t)
    if p is None:
        return set(SLOT_NAMES)
    by_name = {v: k for k, v in SLOT_NAMES.items()}
    return {by_name[s] for s in p["slots"]}


# ------------------------------------------------------------------ gear rules
def _type_class(t: Tables, it: Item) -> str:
    """The class of the item's own ItemTypes row (the game checks that row only)."""
    d = t.item(it.code)
    if not d:
        return ""
    return (t.type_row.get(d.type, {}).get("Class", "") or "").strip()


def slot_for(t: Tables, act: int, it: Item) -> int:
    """The body location the item goes to on a merc of `act`; MercError if it cannot wear it."""
    d = t.item(it.code)
    if d is None:
        raise MercError(f"unknown item code {it.code.strip()!r}")
    rule = GEAR_RULES.get(act)
    if rule is None:
        raise MercError(f"no gear rules for an act {act} mercenary")
    for ty, loc in ARMOR_SLOTS.items():
        if t.is_type(it.code, ty):
            return loc
    if any(t.is_type(it.code, ty) for ty in rule["weapon"]):
        if d.twohanded and not rule["two_handed"]:
            raise MercError("this mercenary cannot use two-handed weapons")
        return RIGHT
    if any(t.is_type(it.code, ty) for ty in rule["left"]):
        return LEFT
    raise MercError(f"an act {act} mercenary cannot use {_kind(t, it)}")


_KIND_TAG = re.compile(r"\s*(?:\[[^\]]*\]|\d+|type)$")


def _a(word: str) -> str:
    return f"{'an' if word and word[0].lower() in 'aeiou' else 'a'} {word}"


def class_item_reason(cls: str, act: int) -> str:
    name = CLASSES[CLASS_CODES.index(cls)] if cls in CLASS_CODES else cls
    return f"it is {_a(name)} item, which an act {act} mercenary cannot use"


def _kind(t: Tables, it: Item) -> str:
    d = t.item(it.code)
    row = t.type_row.get(d.type, {}) if d else {}
    raw = row.get("ItemType", "").strip()
    if not raw:
        return (d.type if d else it.code).strip().lower() + "s"
    name = _KIND_TAG.sub("", raw.lower()) or raw.lower()
    if name == "hand to hand":
        return "claws"
    if name.endswith("s"):
        return name
    if name.endswith(("fe", "ff")):
        return name[:-2] + "ves"
    return name + "s"


def _is_broken(it: Item) -> bool:
    """Broken as the game takes it: the saved broken flag, or no durability left of a max above 0 (sheet._broken)."""
    return bool(
        it.flag(FLAG_BROKEN)
        or (it.durability and it.durability[1] > 0 and it.durability[0] <= 0)
    )


def _counted(others: list[Item]) -> list[Item]:
    """The worn items whose stats the mercenary has: not broken and identified."""
    return [
        o
        for o in others
        if not _is_broken(o) and (o.compact or o.flag(FLAG_IDENTIFIED))
    ]


# Hireling.txt act -> the merc's MonStats class id (sheet._MERC_CLASS_ITEMS, the class part of the
# requirement check); 0 for the acts that may use no class items (GEAR_RULES[act]["classes"] empty).
_MERC_MON_CLASS = {1: 271, 3: 359, 5: 560}
# an item type's ItemTypes Class -> the merc that may wear it (merc_have without an act)
_CLASS_MON_CLASS = {"ama": 271, "sor": 359, "pal": 359, "bar": 560}


def _intrinsic_problem(
    t: Tables, act: int, it: Item, *, check_slot: bool = True
) -> str | None:
    """The first rule `it` breaks on a merc of `act` that its stats play no part in (check_item's order
    and words): quest item, a type this merc cannot use, class item, not identified, broken; with
    `check_slot`, worn elsewhere than its body location. None = it passes them."""
    d = t.item(it.code)
    if (
        d and d.quest
    ):  # the tables decide: flag bit 0 is also set on ordinary items a hireling already wears
        return "quest items cannot be given to a mercenary"
    try:
        loc = slot_for(t, act, it)
    except MercError as e:
        return str(e)
    cls = _type_class(t, it)
    if cls and cls not in GEAR_RULES[act]["classes"]:
        return class_item_reason(cls, act)
    if not it.compact and not it.flag(FLAG_IDENTIFIED):
        return "the item is not identified"
    if _is_broken(it):
        return "the item is broken"
    if check_slot and (it.mode != MODE_EQUIPPED or it.location != loc):
        return f"belongs in the {SLOT_NAMES.get(loc, f'body location {loc}')}"
    return None


def _req_ctx(t: Tables, level: int, stats: dict, mon_class: int, ws: list):
    """The merc's lean sheet context over `ws` (sheet.Worn) and the rebuild that recounts it from the
    active items: their own lists and sockets and the set bonuses that are on (sheet.compute_merc's
    build without Armor.txt's block and speed, which no requirement reads)."""
    from . import sheet as sheetmod

    ctx = sheetmod.Ctx(
        t=t,
        level=level,
        class_id=0,
        ops=sheetmod._op_table(t),
        player=False,
        lean=True,
        mon_class=mon_class,
        base={("strength", 0): stats["strength"], ("dexterity", 0): stats["dexterity"]},
    )

    def rebuild() -> None:
        ctx.parts = []
        for w in ws:
            if w.active:
                ctx.parts.extend(sheetmod._own_parts(t, w))
        for label, kind, st in sheetmod.set_lists(t, ws):
            if kind != "note":
                sheetmod._add_list(t, ctx, label, kind, st)
        sheetmod._rebuild(ctx)

    return ctx, rebuild


def merc_have(
    level: int,
    stats: dict,
    others: list[Item],
    t: Tables | None = None,
    act: int | None = None,
    *,
    in_hand: Item | None = None,
) -> dict[str, int]:
    """The mercenary's level and effective strength/dexterity with `others` counted, as the game's
    requirement check reads them (D2Common 6FD76DB0: the unit's current stats). With `t`, worked out by
    the sheet's own arithmetic (sheet.compute_merc): each counted item's own lists and what its sockets
    add (gems, runes, jewels), the set bonuses that are on (a lone set item's partial lists are not), and
    the ops onto strength and dexterity (per-level stats, op 2: value x level >> op param), after the
    game's refresh of the worn items (sheet.check_requirements, D2Game 6FCF51A0): an item whose own
    requirements are not met gives nothing. `act` names the merc (its class test and gear rules); without
    it the class comes from the first class item worn. `in_hand`: an equipped hand item being tested
    against `others`, present inertly so a quiver in the other hand sees its weapon without `in_hand`
    contributing stats. Without `t`, the counted items' plain strength and dexterity."""
    if t is None:
        worn = _counted(others)

        def plain(stat: str) -> int:
            return sum(
                s["value"] for o in worn for s in o.own_stats() if s.get("stat") == stat
            )

        return {
            "level": level,
            "str": stats["strength"] + plain("strength"),
            "dex": stats["dexterity"] + plain("dexterity"),
        }
    from . import sheet as sheetmod

    if act is not None:
        mon_class = _MERC_MON_CLASS.get(act, 0)
    else:
        mon_class = next(
            (
                _CLASS_MON_CLASS[c]
                for c in (_type_class(t, o) for o in others)
                if c in _CLASS_MON_CLASS
            ),
            0,
        )
    ws = []
    for o in others:
        if act is not None:
            bad = _intrinsic_problem(t, act, o, check_slot=False)
        else:
            bad = None if _counted([o]) else "not counted"
        if bad and not (o.mode == MODE_EQUIPPED and o.location in (RIGHT, LEFT)):
            continue  # off, and no quiver looks for it in the other hand
        w = sheetmod.Worn(o, sheetmod._slot_name(o), sheetmod._item_name(t, o))
        if bad:
            # still in the hand for its quiver (D2Game 6FCF1830), its own stats off
            w.active, w.reason = False, bad
        ws.append(w)
    if (
        in_hand is not None
        and in_hand.mode == MODE_EQUIPPED
        and in_hand.location in (RIGHT, LEFT)
    ):
        w = sheetmod.Worn(
            in_hand, sheetmod._slot_name(in_hand), sheetmod._item_name(t, in_hand)
        )
        w.active, w.reason = False, "pending"
        ws.append(w)
    ctx, rebuild = _req_ctx(t, level, stats, mon_class, ws)
    rebuild()
    sheetmod.check_requirements(t, ctx, ws, rebuild)
    return {
        "level": level,
        "str": sheetmod.total(ctx, "strength"),
        "dex": sheetmod.total(ctx, "dexterity"),
    }


def check_item(
    t: Tables, act: int, level: int, stats: dict, it: Item, others: list[Item]
) -> int:
    """The slot `it` goes to on this merc, after every rule; MercError naming the first rule broken.
    `others`: the merc's other worn items (what merc_have counts of them: their strength and dexterity
    with sockets, per-level stats and the set bonuses that are on, after the game's refresh takes off
    the ones whose own requirements are unmet; broken or unidentified ones give none; auras are not
    counted). Unlike `worn_problems` (which `merc_equip` and `merc_rank` use), this does not count
    `it`'s own stats or set bonuses toward its own requirements."""
    why = _intrinsic_problem(t, act, it, check_slot=False)
    if why:
        raise MercError(why)
    loc = slot_for(t, act, it)
    req = it.requirements(t)
    in_hand = None
    if t is not None and loc in (RIGHT, LEFT):
        from . import sheet as sheetmod

        others = [
            o
            for o in others
            if not (
                o.mode == MODE_EQUIPPED
                and o.location in (RIGHT, LEFT)
                and (o.location == loc or sheetmod.hands_misfit(t, it, o, None))
            )
        ]
        in_hand = it.copy()
        in_hand.set_position(MODE_EQUIPPED, loc, loc, 0, 0)
    have = merc_have(level, stats, others, t, act=act, in_hand=in_hand)
    for key, label in (("level", "level"), ("str", "strength"), ("dex", "dexterity")):
        if req.get(key, 0) > have[key]:
            raise MercError(f"needs {label} {req[key]}; the mercenary has {have[key]}")
    return loc


def _worn_eval(
    t: Tables,
    act: int,
    level: int,
    stats: dict,
    items: list[Item],
    *,
    equipped_only: bool = False,
    bowless_quiver: bool = True,
) -> tuple[dict[int, str], dict[str, int]]:
    """worn_problems' {index in `items`: why} and the merc's level/strength/dexterity after the refresh."""
    from . import sheet as sheetmod

    problems: dict[int, str] = {}
    for i, it in enumerate(items):
        if equipped_only and it.mode != MODE_EQUIPPED:
            continue
        why = _intrinsic_problem(t, act, it, check_slot=True)
        if why:
            problems[i] = why
    ws = []
    for i, it in enumerate(items):
        if it.mode == MODE_EQUIPPED:
            w = sheetmod.Worn(it, sheetmod._slot_name(it), sheetmod._item_name(t, it))
            w.active = i not in problems
            ws.append((i, w))
    worn = [w for _i, w in ws]
    ctx, rebuild = _req_ctx(t, level, stats, _MERC_MON_CLASS.get(act, 0), worn)
    rebuild()
    sheetmod.check_requirements(t, ctx, worn, rebuild)
    have = {
        "level": level,
        "str": sheetmod.total(ctx, "strength"),
        "dex": sheetmod.total(ctx, "dexterity"),
    }
    for i, w in ws:
        if i in problems or w.active:
            continue
        if w.reason.endswith(sheetmod.NO_BOW_BESIDE):
            if bowless_quiver:
                problems[i] = w.reason
            continue
        req = w.item.requirements(t)
        problems[i] = next(
            (
                f"needs {label} {req[key]}; the mercenary has {have[key]}"
                for key, label in (
                    ("level", "level"),
                    ("str", "strength"),
                    ("dex", "dexterity"),
                )
                if req.get(key, 0) > have[key]
            ),
            w.reason,
        )
    return problems, have


def worn_problems(
    t: Tables,
    act: int,
    level: int,
    stats: dict,
    items: list[Item],
    *,
    equipped_only: bool = False,
    bowless_quiver: bool = True,
) -> dict[int, str]:
    """{index in `items`: why} for the merc's items it cannot use, as its sheet finds them
    (sheet.compute_merc): the rules no stat plays a part in (_intrinsic_problem), then the game's
    refresh of the worn items (sheet.check_requirements, D2Game 6FCF51A0) over the rest, so an item
    whose +Strength or +Dexterity carries its own requirement stays on and one taken off holds up no
    other. `equipped_only`: leave the items not worn out. `bowless_quiver`: name a quiver with no bow
    of its type in the other hand (it may be held so, D782.3; only its stats are off)."""
    return _worn_eval(
        t,
        act,
        level,
        stats,
        items,
        equipped_only=equipped_only,
        bowless_quiver=bowless_quiver,
    )[0]


def edit_problem(
    t: Tables,
    act: int,
    level: int,
    stats: dict,
    before_items: list[Item],
    after_items: list[Item],
    idx: int,
) -> str | None:
    """First worn-item rule broken by editing `before_items[idx]` to `after_items[idx]`, or None
    (sheet.worn_edit_problem for the merc): an item that passed before and fails now, or the edited
    item when the edit raised a requirement past what the merc has."""
    req_before = (
        before_items[idx].requirements(t) if 0 <= idx < len(before_items) else None
    )
    req_after = (
        after_items[idx].requirements(t) if 0 <= idx < len(after_items) else None
    )
    probs_b, _ = _worn_eval(
        t, act, level, stats, before_items, equipped_only=True, bowless_quiver=False
    )
    probs_a, have_a = _worn_eval(
        t, act, level, stats, after_items, equipped_only=True, bowless_quiver=False
    )
    for j, m_it in enumerate(after_items):
        why = probs_a.get(j)
        if why is None:
            continue
        passed_before = (
            j < len(before_items)
            and before_items[j].mode == MODE_EQUIPPED
            and j not in probs_b
        )
        raised = (
            j == idx
            and req_before is not None
            and req_after is not None
            and any(
                req_after.get(k, 0) > req_before.get(k, 0)
                and req_after.get(k, 0) > have_a[k]
                for k in ("level", "str", "dex")
            )
        )
        if passed_before or raised:
            return f"{m_it.describe(t)['name']}: {why}"
    return None


def check_gear(
    t: Tables, act: int, level: int, stats: dict, items: list[Item]
) -> list[str]:
    """Problems with every worn item for a merc of this act/level (empty list = all fine)."""
    probs = worn_problems(
        t, act, level, stats, items, equipped_only=False, bowless_quiver=False
    )
    return [
        f"{items[i].describe(t)['name']}: {why}" for i, why in sorted(probs.items())
    ]


# ------------------------------------------------------------------ header
def header(prefix: bytes | bytearray) -> dict:
    flags, seed, name, mid, exp = struct.unpack_from("<IIHHI", prefix, OFF_MERC_FLAGS)
    return {
        "flags": flags,
        "seed": seed,
        "name_index": name,
        "id": mid,
        "experience": exp,
    }


def write_header(
    prefix: bytearray, *, flags: int, seed: int, name_index: int, mid: int, exp: int
) -> None:
    struct.pack_into(
        "<IIHHI", prefix, OFF_MERC_FLAGS, flags, seed, name_index, mid, exp
    )


def rules_summary() -> dict:
    """What each act's merc may hold, as ItemTypes codes (for the page and the chat)."""
    return {
        str(a): {
            "armor": sorted(ARMOR_SLOTS),
            "weapon": list(r["weapon"]),
            "left_hand": list(r["left"]),
            "two_handed": r["two_handed"],
            "class_items": sorted(r["classes"]),
        }
        for a, r in GEAR_RULES.items()
    }
