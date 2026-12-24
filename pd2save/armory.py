"""Turn a PD2 armory character (api.projectdiablo2.com JSON) into a single-player character.

Forge card #228, DECISIONS 39. The bot host fetches the JSON (discordbot/armory.py) and sends it here;
this module never goes to the network. Everything is built with the installed build's own tables:

* The character starts as the level-1 template turned into the armory's class (as `create` does),
  then gets the armory's level, experience, base attributes, unspent points, hard skill points and
  gold carried (not stash gold, which PD2 keeps in the shared stash, D522.2). Life, mana and stamina are the class's base values for that level and those attributes
  (CharStats.txt, the game's own arithmetic as in `Character.set_level`, DECISIONS 32); the armory
  shows values with gear, which a save does not store. The quest rewards that change the sheet and
  that the armory cannot show are given as done in every difficulty (D381.1, `_quest_rewards`): the
  three Potions of Life and Anya's three scrolls.
* Items are built from the armory's structured modifiers (stat names from ItemStatCost.txt and their
  values), not from tooltip text. The armory reports the save fields of each item (item level, quality,
  picture id, class-specific affix id, sockets, ethereal, defense, durability, quantity); what it does
  not give is looked up by name in the installed tables: the unique and set row, the magic prefix and
  suffix, the runeword row. A socketed item's modifiers include what its gems, runes and jewels add,
  so their share is taken off again.
* Anything the installed tables do not know, or a value that does not fit the build's save widths,
  makes that one item a gap: it is left out and reported, never guessed. Caveats on converted items
  (a rare's name, a poison value rebuilt from the rounded total) are reported as well, one line per item.
* pd2.tools' copy of the character (D320.1), when the bot host sends one: older copies hold a rare's
  name and affix ids and poison as stored. They replace those defaults only on an item the copy is
  checked to be (same id, same item) and only when the installed tables confirm them.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re

from . import merc as mercmod
from . import tooltip
from .bits import BitWriter
from .d2s import DIFFICULTIES, NAME_RE, OFF_STATUS, Character
from .items import (
    FLAG_ETHEREAL,
    FLAG_IDENTIFIED,
    FLAG_PERSONALIZED,
    FLAG_RUNEWORD,
    ITEM_HEADER,
    ITEM_VERSION,
    MODE_EQUIPPED,
    MODE_SOCKET,
    MODE_STORED,
    PAGE_INVENTORY,
    PAGE_STASH,
    STAT_ARMORCLASS,
    STAT_DURABILITY,
    STAT_MAXDURABILITY,
    STAT_NUMSOCKETS,
    _GROUPS,
    _template_flags,
    _widths,
    Item,
    ItemList,
    ItemParseError,
    base_max_durability,
    build_item,
    column_set,
    parse_item,
    stat_id_bits,
)
from .tables import CLASS_CODES, CLASSES, Tables

EQUIPPED, INVENTORY = 0, 1  # armory location.storage_id
STATUS_EXPANSION, STATUS_HARDCORE, STATUS_DIED, STATUS_LADDER = 0x20, 0x04, 0x08, 0x40
NOTES = [
    "The personal stash is not included: the armory does not show it.",
    "Belt contents and what is inside the Horadric Cube are not in the armory either.",
    "Quests and waypoints are not in the armory: the character starts with none done "
    "(unlock difficulties with the progress editor or the difficulty option), except the two "
    "below.",
    "Quest rewards the armory cannot show are given as done in all three difficulties (D381.1): "
    "the three Potions of Life (The Golden Bird, +60 life) and Anya's three scrolls (Prison of Ice, "
    "+30 to every resistance). Take a scroll back in the quest editor if the character never read it.",
    "Life, mana and stamina are the base values for this level and these attributes, plus the "
    "three Potions of Life; the game adds gear and skills on top.",
    "Imported as a softcore, non-ladder single-player character.",
]


# D2MOO D2Game/src/ITEMS/ItemMode.cpp: drinking the Golden Bird's Potion of Life does
# STATLIST_AddUnitStat(pUnit, STAT_MAXHP, 5120, 0): +20 base max life (raw, 8 fraction bits).
POTION_OF_LIFE_RAW = 5120
GOLDEN_BIRD, PRISON_OF_ICE = (
    (2, 3),
    (4, 2),
)  # (act, quest) as d2s.QUEST_EXTRAS keys them

ARMORY = "PD2 armory"
ARMORY_PT = "PD2 armory + pd2.tools"  # an item some of whose data came from pd2.tools' copy (D320.1)


class ArmoryDataError(ValueError):
    """The armory JSON cannot be used at all (missing character, unknown class...)."""


class Gap(Exception):
    """One item that cannot be converted; the message says why."""


# ---------------------------------------------------------------- names


def legal_name(name: str) -> str:
    """The armory name as a single-player name: letters with at most one '-' or '_' in the middle,
    2-15 characters (validate_name's rule). Other characters are dropped."""
    out, sep = [], False
    for ch in str(name or ""):
        if ch.isascii() and ch.isalpha():
            out.append(ch)
        elif ch in "-_" and out and not sep:
            out.append(ch)
            sep = True
    s = "".join(out).rstrip("-_")[:15].rstrip("-_")
    if not NAME_RE.fullmatch(s) or len(s) < 2:
        s = "Imported"
    return s


_ROMAN = [
    "II",
    "III",
    "IV",
    "V",
    "VI",
    "VII",
    "VIII",
    "IX",
    "X",
    "XI",
    "XII",
    "XIII",
    "XIV",
    "XV",
]


def free_name(name: str, taken: set[str]) -> str:
    """`name` if no character has it (names compare without case), else the first free one of
    name_II, name_III ... (single-player names cannot hold digits, so "critBarb2" is not possible;
    a name that already has its one '-' or '_' gets the numeral without one)."""
    low = {n.lower() for n in taken}
    if name.lower() not in low:
        return name
    sep = "" if ("-" in name or "_" in name) else "_"
    for numeral in _ROMAN + [a + b for a in "ABCDEFGHIJ" for b in "ABCDEFGHIJ"]:
        stem = name[: 15 - len(sep) - len(numeral)].rstrip("-_")
        cand = f"{stem}{sep}{numeral}"
        if NAME_RE.fullmatch(cand) and cand.lower() not in low:
            return cand
    raise ArmoryDataError("no free name left for this character")


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", tooltip.clean(str(s or "")).lower())


# ---------------------------------------------------------------- modifiers -> stats


def _int(v, what: str) -> int:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or (isinstance(v, float) and not v.is_integer())
    ):
        raise Gap(f"{what}: value {v!r} is not a whole number")
    return int(v)


# Armory names that stand for a group of stats, with the stat the group is read from in the
# installed tables (dgrp for all resistances / all attributes, tooltip's damage pairs for ranges).
_DGRP = {"all_resist": "fireresist", "all_attributes": "strength"}
_RANGE = {
    "firedam": "firemindam",
    "lightdam": "lightmindam",
    "magicdam": "magicmindam",
    "colddam": "coldmindam",
    "poisondam": "poisonmindam",
}
_SUMMED_FIRST = set(_RANGE) | {"maxdamage_percent"}  # see _own_modifiers


def _dgrp_members(t: Tables, lead: str) -> list[str]:
    sd = t.stat(lead)
    if sd is None or not sd.dgrp:
        return []
    return [
        s.name
        for s in sorted(t.stats_by_id.values(), key=lambda s: s.id)
        if s.dgrp == sd.dgrp
    ]


def _add(out: dict, t: Tables, stat: str, value: int, param: int = 0) -> None:
    sd = t.stat(stat)
    if sd is None:
        raise Gap(f"the installed build has no stat {stat!r}")
    key = (sd.id, param if sd.sets[0][2] > 0 else 0)
    out[key] = out.get(key, 0) + value


def _perlevel_raw(t: Tables, sd, value, level: int | None, notes: list) -> int:
    """Saved value of a stat the game scales by the character level (op 2-5, statvalue * level >>
    op param). The armory gives op 2-3 stats as the rate ("+1.5 to Life (Based on Character Level)"
    is saved as 12 with op param 3; checked against Natalya's Shadow hp/lvl 12 and Infinity's
    vit/lvl 4 = 0.5) and op 4-5 as the saved value itself (op 5: Pride's dmg%/lvl 32 and Hellslayer's
    24 in this build's tables are what the armory shows; op 4, card #250: critBarb's crafted Plated
    Belt shows ac/lvl 4 = Paleocene's par 4, Nuknooob's Hyperion Javelin dmg/lvl 4 beside att/lvl
    16.5 = Trump's par 4 and 33, one affix row)."""
    bits = sd.sets[0][0]
    if sd.op in (4, 5) and float(value).is_integer() and 0 <= value < (1 << bits):
        return int(value)
    rate = value * (1 << sd.op_param)
    if float(rate).is_integer() and 0 <= rate < (1 << bits):
        return int(rate)
    raise Gap(f"{sd.name} {value} (based on level) does not map to a saved value")


# ---------------------------------------------------------------- pd2.tools' copy (D320.1)
#
# pd2.tools keeps the armory answer it last scraped. Copies scraped before the armory dropped them
# (seasons 11-12 and part of 13, measured 2026-11-21) carry a rare's name and affix ids and poison as
# stored. The armory stays the truth: a copy's item is used only when its `id` is an armory item's and
# it is still the same item (same base, quality, ethereal, sockets and modifiers), and every id it
# gives is checked against the installed tables before it replaces a default.

# an old answer names a group by one of its stats (SchnullerMund's mercenary bow: secondary_maxdamage
# [17] where today's armory says max_damage [17]); a name that still differs makes the item "changed"
_PT_RANGE = {
    "firemindam": "firedam",
    "lightmindam": "lightdam",
    "magicmindam": "magicdam",
    "coldmindam": "colddam",
    "mindamage": "min_damage",
    "secondary_mindamage": "min_damage",
    "maxdamage": "max_damage",
    "secondary_maxdamage": "max_damage",
}


# an older answer's 1- and 2-value elemental damage (D330.1): the group under its first stat's name
_OLD_GROUP = {
    "firemindam": ("firedam", "Fire"),
    "lightmindam": ("lightdam", "Lightning"),
    "magicmindam": ("magicdam", "Magic"),
    "coldmindam": ("colddam", "Cold"),
}


def _today_mod(m: dict) -> dict:
    """One modifier of an older armory answer under today's name, or as it is (D310.1, D330.1)."""
    name, vals = m.get("name"), m.get("values")
    if not isinstance(vals, list) or not all(_isint(v) for v in vals):
        return m
    if name == "coldmindam" and len(vals) == 3:
        return dict(m, name="colddam")
    if name not in _OLD_GROUP:
        return m
    today, word = _OLD_GROUP[name]
    if len(vals) == 2:
        return dict(m, name=today)
    if len(vals) == 1:
        # the older answer gives only the maximum; the minimum is in its label ("Adds 5-30 Fire Damage")
        g = re.fullmatch(
            rf"Adds (\d+)-(\d+) {word} Damage", str(m.get("label") or "").strip()
        )
        if g and int(g.group(2)) == vals[0] and int(g.group(1)) <= vals[0]:
            return dict(m, name=today, values=[int(g.group(1)), vals[0]])
    return m


def _today_names(data: dict) -> dict:
    """`data` with an older armory answer's elemental damage under today's group names.

    Older answers (the ones pd2.tools stored) name a damage group by its first stat. Three forms:
    * `coldmindam [min, max, length]` is today's `colddam` (D310.1; Vampire Gaze [30, 60, 100] in both);
    * `firemindam`, `lightmindam`, `magicmindam`, `coldmindam [min, max]` are today's `firedam`,
      `lightdam`, `magicdam`, `colddam` with the same two values (D311.1: S_K's fire charms) (D330.1: Highlord's Wrath [1, 300], Pride [50, 280], Lava
      Gout [26, 92], S_K's Wrath and charms, in both answers). None of these stats has a parameter,
      so two values can only be the group;
    * `firemindam [max]` with the label "Adds min-max Fire Damage" (Call to Arms and its Ral Rune:
      [30], "Adds 5-30", today's `firedam [5, 30]`) is the group with the label's minimum. A single
      value whose label does not say so stays the one stat it names.
    Poison (`poisonmindam`, D320.1) is left as it is."""

    def mods(ms):
        if not isinstance(ms, list):
            return ms
        return [_today_mod(m) if isinstance(m, dict) else m for m in ms]

    def items(its):
        if not isinstance(its, list):
            return its
        out = []
        for a in its:
            if isinstance(a, dict):
                a = dict(
                    a,
                    **{
                        k: f(a[k])
                        for k, f in (("modifiers", mods), ("socketed", items))
                        if k in a
                    },
                )
            out.append(a)
        return out

    out = dict(data, items=items(data.get("items")))
    if isinstance(data.get("mercenary"), dict):
        out["mercenary"] = dict(
            data["mercenary"], items=items(data["mercenary"].get("items"))
        )
    return out


def _isint(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _poison_total(per_frame: int, frames: int) -> int:
    """What the armory shows for a stored poison value: per frame * frames / 256, rounded half up
    (70 item pairs of both answers, 2026-11-21: 20 per frame for 50 frames shows 4, not 3)."""
    return (2 * per_frame * frames + 256) // 512


def _pt_exact_poison(arm: list, pt: list) -> list | None:
    """pd2.tools' stored [min, max, frames] if it shows the armory's poisondam [min, max, seconds]."""
    if len(arm) != 3 or len(pt) != 3 or not all(_isint(v) for v in arm + pt):
        return None
    lo, hi, secs = arm
    mn, mx, frames = pt
    if (
        frames != secs * 25
        or frames <= 0
        or (_poison_total(mn, frames), _poison_total(mx, frames)) != (lo, hi)
    ):
        return None
    return [mn, mx, frames]


def _pt_mods_same(arm: list, pt: list) -> bool:
    """The armory's and the copy's modifiers are the same stats with the same values (the copy may give
    poison as stored and name a damage group by its first stat)."""

    def norm(mods, side):
        out = []
        for m in mods if isinstance(mods, list) else []:
            if not isinstance(m, dict):
                return None
            name, vals = m.get("name"), m.get("values")
            if not isinstance(name, str) or not isinstance(vals, list):
                return None
            if side == "pt" and name in _PT_RANGE:
                name = _PT_RANGE[name]
            out.append((name, json.dumps(vals), bool(m.get("corrupted"))))
        return out

    a, p = norm(arm, "a"), norm(pt, "pt")
    if a is None or p is None:
        return False
    # the copy's `firemindam [max]` (its label, which held the minimum, is not sent: D330.1) is the
    # armory's `firedam [min, max]` when the armory has that group with the same maximum
    groups = {
        g for g, _ in _OLD_GROUP.values()
    }  # (the copy's names are already today's here)
    for i, (name, vals, cor) in enumerate(p):
        if name in groups and len(json.loads(vals)) == 1:
            mx = json.loads(vals)[0]
            hit = next(
                (
                    x
                    for x in a
                    if x[0] == name
                    and x[2] == cor
                    and len(json.loads(x[1])) == 2
                    and json.loads(x[1])[1] == mx
                ),
                None,
            )
            if hit is not None:
                p[i] = hit
    pa = [x for x in a if x[0] == "poisondam"]
    pp = [x for x in p if x[0] == "poisonmindam"]
    if len(pa) != len(pp) or len(pa) > 1:
        return False
    if pa and (
        pa[0][2] != pp[0][2]
        or _pt_exact_poison(json.loads(pa[0][1]), json.loads(pp[0][1])) is None
    ):
        return False
    rest_a = sorted(x for x in a if x[0] != "poisondam")
    rest_p = sorted(x for x in p if x[0] != "poisonmindam")
    return rest_a == rest_p


def _pt_same(a: dict, p: dict) -> bool:
    """The copy's item `p` is still the armory's item `a` (same id is checked by the caller)."""
    qa = a.get("quality") if isinstance(a.get("quality"), dict) else {}
    qp = p.get("quality") if isinstance(p.get("quality"), dict) else {}
    return (
        a.get("base_code") == p.get("base_code")
        and qa.get("id") == qp.get("id")
        and bool(a.get("is_ethereal")) == bool(p.get("is_ethereal"))
        and a.get("socket_count") == p.get("socket_count")
        and len(a.get("socketed") or []) == len(p.get("socketed") or [])
        and _pt_mods_same(a.get("modifiers") or [], p.get("modifiers") or [])
    )


def _pt_index(pt) -> dict:
    """{item id: pd2.tools item} over its items, mercenary items and socketed items; an id seen twice
    is left out (it cannot say which item it is)."""
    out: dict = {}
    dup: set = set()

    def walk(items):
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            i = it.get("id")
            if _isint(i):
                if i in out:
                    dup.add(i)
                out[i] = it
            walk(it.get("socketed"))

    if isinstance(pt, dict):
        walk(pt.get("items"))
        walk(
            (pt.get("mercenary") or {}).get("items")
            if isinstance(pt.get("mercenary"), dict)
            else None
        )
    for i in dup:
        out.pop(i, None)
    return out


def _with_exact_poison(ctx: "Ctx", items: list) -> list[list]:
    """The modifiers of an item and its socketed items, each poisondam carrying pd2.tools' stored
    values ("exact") when every one of them that has poison has them (the parent's merged poison is
    taken apart with its children's, so both must be in the same units); else the armory's as they are."""
    out, exact_all, any_poison = [], True, False
    for it in items:
        mods = (
            [m for m in (it.get("modifiers") or []) if isinstance(m, dict)]
            if isinstance(it, dict)
            else []
        )
        p = ctx.pt_item(it) if isinstance(it, dict) else None
        pmods = (
            [m for m in (p.get("modifiers") or []) if isinstance(m, dict)] if p else []
        )
        pp = next(
            (m.get("values") for m in pmods if m.get("name") == "poisonmindam"), None
        )
        new = []
        for m in mods:
            if m.get("name") == "poisondam":
                any_poison = True
                ex = (
                    _pt_exact_poison(list(m.get("values") or []), list(pp))
                    if isinstance(pp, list)
                    else None
                )
                if ex is None:
                    exact_all = False
                else:
                    m = dict(m, exact=ex)
            new.append(m)
        out.append(new)
    if any_poison and not exact_all:
        out = [
            [{k: v for k, v in m.items() if k != "exact"} for m in mods] for mods in out
        ]
    return out


def _hidden_twins(t: Tables) -> dict[str, tuple[str, int]]:
    """{shown stat: (working stat, its param)} for the properties that write two stats of which the
    armory shows one (D355.2). Properties.txt `coldskill`: func 21 `item_elemskill` with the element in
    val1, the stat SKILLS_GetBonusSkillLevel reads and that has no description, then func 3
    `item_elemskill_cold` with the same value, PD2's own stat that only carries the line "+2 to Cold
    Skills". The game writes both on the item; the armory lists stats by their description, so only
    the second. Read from the installed Properties.txt: a func-21 stat without a description followed
    by a func-3 stat."""
    cache = t.__dict__.setdefault("_armory_hidden_twins", {})
    if not cache:
        for row in t.properties.values():
            for i in range(1, 7):
                work, shown = (
                    row.get(f"stat{i}", "").strip(),
                    row.get(f"stat{i + 1}", "").strip(),
                )
                if (
                    tooltip._int(row.get(f"func{i}", "")) != 21
                    or tooltip._int(row.get(f"func{i + 1}", "")) != 3
                ):
                    continue
                sd = t.stat(work)
                if sd is None or t.stat(shown) is None or sd.descfunc or shown == work:
                    continue
                cache.setdefault(shown, (work, tooltip._int(row.get(f"val{i}", ""))))
        cache.setdefault("", ("", 0))  # an install without such rows is not read again
    return cache


def _mod_stats(
    t: Tables, m: dict, bdef, is_weapon: bool, level: int | None, notes: list
) -> dict:
    """{(stat id, param): value} for one armory modifier."""
    name, vals = m.get("name"), m.get("values")
    if not isinstance(name, str) or not isinstance(vals, list) or not vals:
        raise Gap(f"modifier {name!r} has no values")
    out: dict = {}
    if name in _DGRP:
        members = _dgrp_members(t, _DGRP[name])
        if not members:
            raise Gap(f"the installed build has no group for {name}")
        for s in members:
            _add(out, t, s, _int(vals[0], name))
        return out
    if name in _RANGE:
        row = next((p for p in tooltip._DAMAGE_PAIRS if p[0] == _RANGE[name]), None)
        if row is None:
            raise Gap(f"no damage pair for {name}")
        lo, hi, length = row[0], row[1], row[2]
        vmin, vmax = (
            _int(vals[0], name),
            _int(vals[1] if len(vals) > 1 else vals[0], name),
        )
        ex = m.get("exact")
        if lo.startswith("poison") and isinstance(ex, list) and len(ex) == 3 and length:
            # as stored, from pd2.tools' copy of an older armory answer (D320.1): per frame, frames
            vmin, vmax, n = (_int(v, name) for v in ex)
            if n <= 0:
                raise Gap("poison damage without a length")
            _add(out, t, length, n)
            _add(out, t, lo, vmin)
            _add(out, t, hi, vmax)
            return out
        if length and len(vals) > 2:
            n = _int(vals[2], name)
            if lo.startswith("poison"):
                # Shown as the total over n seconds (stat * frames // 256, frames = seconds * 25):
                # rebuilt as the smallest per-frame value that shows the same total.
                frames = n * 25
                if frames <= 0:
                    raise Gap("poison damage without a length")
                vmin, vmax = (math.ceil(v * 256 / frames) for v in (vmin, vmax))
                notes.append(
                    "poison damage rebuilt from the rounded total the armory shows"
                )
                n = frames
            _add(out, t, length, n)
        _add(out, t, lo, vmin)
        _add(out, t, hi, vmax)
        return out
    if name == "maxdamage_percent":
        mx, mn, _ = tooltip._ENHANCED
        _add(out, t, mx, _int(vals[0], name))
        _add(out, t, mn, _int(vals[1] if len(vals) > 1 else vals[0], name))
        return out
    if name in ("min_damage", "max_damage"):
        tmp: list = []
        one, two = (
            ("mindamage", "secondary_mindamage")
            if name == "min_damage"
            else ("maxdamage", "secondary_maxdamage")
        )
        tooltip._damage(t, tmp, bdef, is_weapon, _int(vals[0], name), one, two)
        for e in tmp:
            out[(e["id"], e.get("param", 0))] = (
                out.get((e["id"], e.get("param", 0)), 0) + e["value"]
            )
        return out
    sd = t.stat(name)
    if sd is None:
        raise Gap(
            f"the installed build has no stat {name!r} (armory on another patch?)"
        )
    pbits = sd.sets[0][2]
    if 2 <= sd.op <= 5 and sd.op_base == "level" and len(vals) == 1:
        out[(sd.id, 0)] = _perlevel_raw(t, sd, vals[0], level, notes)
        return out
    if sd.encode == 2 and len(vals) == 3:  # skill on event: level, skill, chance
        lvl, skill, chance = (_int(v, name) for v in vals)
        out[(sd.id, (skill << 6) | lvl)] = chance
        return out
    if sd.encode == 3 and len(vals) == 4:  # charges: level, skill, charges, max charges
        lvl, skill, cur, mx = (_int(v, name) for v in vals)
        out[(sd.id, (skill << 6) | lvl)] = (mx << 8) | cur
        return out
    if len(vals) == 1:
        out[(sd.id, 0)] = _int(vals[0], name)
        return out
    if len(vals) == 2:  # param, value (a param-less stat ignores the first)
        out[(sd.id, _int(vals[0], name) if pbits else 0)] = _int(vals[1], name)
        twin = _hidden_twins(t).get(name)
        if (
            twin
        ):  # "+2 to Cold Skills": the stat that raises the skills is not shown (D355.2)
            _add(out, t, twin[0], _int(vals[1], name), twin[1])
        return out
    raise Gap(f"{name} with {len(vals)} values is not understood")


def _own_stats(
    t: Tables,
    parent: list,
    children: list[list],
    bdef,
    is_weapon: bool,
    level,
    notes: list,
) -> dict:
    """The parent's own stats: its modifiers without what its socketed items add.

    The armory merges an item's modifiers with its gems', runes' and jewels' (checked on the
    fixtures). Plain stats are summed per stat and parameter, so the children's values come off
    again, compared as stats (a helm's "+30 cold resist" and its jewel's "All Resistances +15" are
    the same stats). For the grouped ones (damage ranges, enhanced damage) the armory sums only the
    first value and shows the item's own for the others (three Rainbow Facets at "Adds 24-38 Cold
    Damage" make the helm read "Adds 72-38"; Call to Arms with Ohm's +45% reads [250, 205]), so the
    item keeps such a group only if its first value is above its children's, with its own others."""

    def stats_of(mods: list) -> dict:
        out: dict = {}
        for m in mods:
            if m.get("name") in _SUMMED_FIRST:
                continue
            for k, v in _mod_stats(t, m, bdef, is_weapon, level, notes).items():
                out[k] = out.get(k, 0) + v
        return out

    own = stats_of(parent)
    for mods in children:
        for k, v in stats_of(mods).items():
            own[k] = own.get(k, 0) - v

    # pd2.tools' stored poison ("exact", D320.1) is merged the same way, so it is taken apart the same
    # way, in its own units (_with_exact_poison gives it to the parent and its children or to none)
    def vals_of(m: dict) -> list:
        return list(m.get("exact") or m.get("values") or [])

    first_sum: dict = {}
    for mods in children:
        for m in mods:
            vals = vals_of(m)
            if m.get("name") in _SUMMED_FIRST and vals:
                first_sum[m["name"]] = first_sum.get(m["name"], 0) + vals[0]
    for m in parent:
        vals = vals_of(m)
        if m.get("name") not in _SUMMED_FIRST or not vals:
            continue
        first = vals[0] - first_sum.pop(m["name"], 0)
        if first > 0:
            part = {"name": m["name"], "values": [first] + vals[1:]}
            if m.get("exact"):
                part = {
                    "name": m["name"],
                    "values": list(m.get("values") or []),
                    "exact": [first] + vals[1:],
                }
            for k, v in _mod_stats(t, part, bdef, is_weapon, level, notes).items():
                own[k] = own.get(k, 0) + v
    return {k: v for k, v in own.items() if v}


# ---------------------------------------------------------------- stat list writing


def _write_stats(w: BitWriter, t: Tables, stats: dict) -> None:
    """Write one stat list (format ITEM_VERSION): by stat id; a group's first stat is followed by its
    partners without their own id (items._GROUPS, a missing partner as 0); a partner whose first
    stat is absent is written on its own; then the end marker."""
    cols = column_set(ITEM_VERSION)
    id_bits = stat_id_bits(ITEM_VERSION)
    pending = dict(stats)
    for key in sorted(stats):
        if key not in pending:
            continue
        sid, param = key
        w.write(sid, id_bits)
        for cur, how in _GROUPS.get(sid, ((sid, "G"),)):
            bits, add, pbits = _widths(t, cur, cols)
            p = param if cur == sid else 0
            v = pending.pop((cur, p), 0)
            name = t.stat(cur).name
            if how == "G" and pbits > 0:
                if not 0 <= p < (1 << pbits):
                    raise Gap(f"{name}: parameter {p} does not fit the installed build")
                w.write(p, pbits)
            elif cur == sid and p:
                raise Gap(f"{name} takes no parameter in the installed build")
            if bits <= 0 or not 0 <= v + add < (1 << bits):
                raise Gap(f"{name} {v} does not fit the installed build's save width")
            w.write(v + add, bits)
    w.write((1 << id_bits) - 1, id_bits)


# ---------------------------------------------------------------- lookups by name


def _row_score(
    t: Tables,
    row: dict,
    stats: dict,
    bdef,
    is_weapon: bool,
    cols: tuple,
    corrupted: set = frozenset(),
) -> int:
    """How many of a UniqueItems/SetItems row's own properties the item has, with a value in range (a
    stat the armory marks corrupted: at least the row's minimum, the corruption adds to it)."""
    score = 0
    for n in range(1, 13):
        pc = row.get(f"{cols[0]}{n}", "").strip()
        # a `*` code is commented out (forge._row_props)
        if not pc or pc.startswith("*"):
            continue
        lo, hi = _int0(row.get(f"{cols[2]}{n}")), _int0(row.get(f"{cols[3]}{n}"))
        par = _par(t, row.get(f"{cols[1]}{n}"))
        if par is None:
            continue
        # skill on event / charges (func 11/19): min/max are chance or charges and level, fixed in the
        # row; the stat's param is skill << 6 | level. The skill is what tells rows apart: an item of an
        # older season keeps its own level and charges (erocdrah's Wisp Projector: Spirit of Barbs level 7,
        # this build's row 2), and a used item has fewer charges left.
        fn = _int0(t.properties.get(pc.lower(), {}).get("func1"))
        for e in tooltip.property_stats(t, pc, par, lo, hi, bdef, is_weapon):
            k = (e["id"], e.get("param", 0))
            if fn in (11, 19):
                ok = any(sid == k[0] and p >> 6 == k[1] >> 6 for sid, p in stats)
            else:
                v = stats.get(k)
                ok = v is not None and (
                    min(lo, hi) <= v <= max(lo, hi)
                    or lo == hi == 0
                    or k in corrupted
                    and v >= min(lo, hi)
                )
            if ok:
                score += 1
                break
    return score


def _par(t: Tables, raw) -> int | None:
    """A table's par column: a number, or a skill given by its Skills.txt name (UniqueItems'
    "charged" rows: "Heart of Wolverine"); None for a name that is no skill."""
    raw = str(raw or "").strip()
    if not raw or raw.lstrip("-").isdigit():
        return _int0(raw)
    return next(
        (
            sid
            for sid, r in t.skills.items()
            if r.get("skill", "").strip().lower() == raw.lower()
        ),
        None,
    )


def _table_id(
    t: Tables,
    a: dict,
    code: str,
    stats: dict,
    bdef,
    is_weapon: bool,
    notes: list,
    rows: list,
    name_of,
    code_col: str,
    what: str,
    level: int | None = None,
) -> int:
    """Row of a unique or set item: by its name (the shown string), preferring the row of its own item
    code, then one of the same base family (an upgraded item keeps the row of the base it was).
    Without a name match (an install whose string tables lack the name): the one row of the item's
    base family whose properties the item has (at least 3/4 of them, in range) clearly best."""
    family = set(bdef.tiers) | {code} if bdef is not None else {code}
    want = _key(a.get("name"))
    named = [i for i in range(len(rows)) if want and _key(name_of(i)) == want]
    exact = [i for i in named if rows[i].get(code_col, "").strip() == code]
    fam = [i for i in named if rows[i].get(code_col, "").strip() in family]
    if exact or fam or named:
        return (exact or fam or named)[0]
    from . import affixmatch

    corrupted, _ = affixmatch.stat_hints(
        a.get("modifiers") or [],
        lambda m: _mod_stats(t, m, bdef, is_weapon, level, []).keys(),
    )
    scored = []
    for i in range(len(rows)):
        if rows[i].get(code_col, "").strip() not in family:
            continue
        n_props = sum(
            1
            for n in range(1, 13)
            if (pc := rows[i].get(f"prop{n}", "").strip()) and not pc.startswith("*")
        )
        score = _row_score(
            t, rows[i], stats, bdef, is_weapon, ("prop", "par", "min", "max"), corrupted
        )
        if n_props and score >= max(2, math.ceil(0.75 * n_props)):
            scored.append((score, i))
    scored.sort(reverse=True)
    if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        i = scored[0][1]
        notes.append(
            f"matched to {what} row {tooltip.clean(name_of(i))!r} by its stats (the name is not "
            "in the installed string tables)"
        )
        return i
    raise Gap(f"this {what} is not in the installed build (armory on another patch?)")


def _unique_id(
    t: Tables, a: dict, code: str, stats: dict, bdef, is_weapon, notes
) -> int:
    return _table_id(
        t,
        a,
        code,
        stats,
        bdef,
        is_weapon,
        notes,
        t.uniques,
        t.unique_name,
        "code",
        "unique",
    )


def _set_id(t: Tables, a: dict, code: str, stats: dict, bdef, is_weapon, notes) -> int:
    return _table_id(
        t,
        a,
        code,
        stats,
        bdef,
        is_weapon,
        notes,
        t.sets,
        t.set_name,
        "item",
        "set item",
    )


def _runeword_id(t: Tables, a: dict, code: str) -> int:
    """The id the game saves for the item's runeword (forge.game_runeword_id: the first complete
    Runes.txt row of its runes that takes the base, by its Name key's string index), found from the
    armory's runeword key (the Runes.txt Name), else its shown name."""
    from . import forge as fg

    rw = a.get("runeword") if isinstance(a.get("runeword"), dict) else {}
    key = str(rw.get("key") or "").strip()
    rows = [r for r in t.runes if key and r.get("Name", "").strip() == key]
    if not rows:  # by the shown name
        want = _key(rw.get("name") or a.get("name"))
        rows = [
            r
            for r in t.runes
            if want
            and _key(t.strings.get(r.get("Name", ""), "") or r.get("Rune Name", ""))
            == want
        ]
    if not rows:
        raise Gap("this runeword is not in the installed build's Runes.txt")
    row = next((r for r in rows if fg.runeword_bases_ok(t, r, code)), rows[0])
    rid = fg.game_runeword_id(t, row, code)
    if rid is None:
        raise Gap(
            "this runeword's Runes.txt Name is in none of the installed string tables"
        )
    return rid


def _base_part(
    t: Tables,
    a: dict,
    code: str,
    rw_id: int,
    merged: dict,
    bdef,
    is_weapon: bool,
    notes: list,
) -> tuple[dict, dict]:
    """(own list, runeword list) of a runeword item from the armory's merged stats: the superior bonus
    (its QualityItems row, the armory's quality sub_id), the automagic affix (class_specifics) and the
    corruption (the CubeMain outcome its `corrupted` stat names: made on the base before the runes, so the
    game keeps it in the magic list, D1143.7, D1149.1) go to the item's own list, the rest to the
    runeword's. Their values are read with the item editor's solver against the runeword row's and their
    own ranges; a total two rolls share is split one legal way.
    A part that cannot be read stays in the runeword's list, as before. Enhanced damage, which the armory
    reports as [total, first list's own], is split by `_enhanced_split` (D273.1)."""
    from . import affixmatch
    from . import forge as fg
    from . import itemedit as ie

    q = (
        (a.get("quality") or {}).get("id")
        if isinstance(a.get("quality"), dict)
        else None
    )
    sub = (
        (a.get("quality") or {}).get("sub_id")
        if isinstance(a.get("quality"), dict)
        else None
    )
    auto = a.get("class_specifics")
    own_props: list = []
    ilvl = a.get("item_level") if isinstance(a.get("item_level"), int) else 99
    try:
        if (
            q == 3
            and isinstance(sub, int)
            and t.quality_item(sub)
            and fg.superior_ok(t, sub, code) is None
        ):
            own_props += fg.superior_props(t, t.quality_item(sub))
        if (
            isinstance(auto, int)
            and not isinstance(auto, bool)
            and t.automagic_row(auto)
        ):
            own_props += fg.automagic_props(t, t.automagic_row(auto))
        sd = t.stat("corrupted")
        corr = affixmatch.corruption_row(
            t,
            code,
            q if isinstance(q, int) else 2,
            ilvl,
            bool(a.get("is_ethereal")),
            merged.get((sd.id, 0)) if sd is not None else None,
            a.get("socket_count") if isinstance(a.get("socket_count"), int) else 0,
        )
        if (
            corr is not None
        ):  # sockets are no stat; corruptnum is the done marker, which the armory does not show
            own_props += [
                p
                for p in fg._cube_props(t, corr, "x", "corruption")
                if p.code not in ("sock", "corruptnum")
            ]
        if not own_props:
            return {}, merged
        rows = [
            r
            for r in t.runes
            if t.runeword_save_id(r) == rw_id and fg.runeword_bases_ok(t, r, code)
        ]
        rw_props = (
            fg._row_props(
                t, rows[0], ("T1Code", "T1Param", "T1Min", "T1Max"), 7, "r", ""
            )
            if rows
            else []
        )
    except fg.ForgeError:
        return {}, merged
    ed_own, ed_rest, merged, skip = _enhanced_split(
        t, rw_props, own_props, merged, bdef, is_weapon, ilvl
    )
    rolls, _ = ie._solve_list(
        t,
        [p for p in rw_props + own_props if p not in skip],
        merged,
        bdef,
        is_weapon,
        ilvl,
        "main",
        "",
    )
    solved = {r.key: r for r in rolls}
    own: dict = {}
    for p in (
        own_props
    ):  # each part that is read exactly moves; one that is not stays where it is
        if ie._state_only(p) or p in skip:
            continue
        if p.rolls():
            r = solved.get(p.key)
            if r is None or r.value is None or r.outside or r.why:
                continue
            c = r.old
        else:
            c = ie._contrib(t, p, bdef, is_weapon, None, ilvl)
            if any(
                merged.get(k, 0) * v <= 0
                or abs(merged.get(k, 0) - own.get(k, 0)) < abs(v)
                for k, v in c.items()
            ):
                continue
        for k, v in c.items():
            own[k] = own.get(k, 0) + v
    rest = {k: v - own.get(k, 0) for k, v in merged.items()}
    for k, v in ed_own.items():
        own[k] = own.get(k, 0) + v
    for k, v in ed_rest.items():
        rest[k] = rest.get(k, 0) + v
    if any(
        solved.get(p.key) is not None and solved[p.key].split
        for p in own_props
        if p not in skip
    ):
        notes.append(
            "its base's own bonus (superior, automagic or corruption) and its runeword share a total; "
            "it was split one legal way"
        )
    return {k: v for k, v in own.items() if v}, {k: v for k, v in rest.items() if v}


def _enhanced_split(
    t: Tables,
    rw_props: list,
    own_props: list,
    merged: dict,
    bdef,
    is_weapon: bool,
    ilvl: int,
) -> tuple[dict, dict, dict, list]:
    """The superior bonus's and the runeword's enhanced damage, told apart (D273.1).

    The armory shows enhanced damage as [max %, min %]: the first is summed over every stat list of the
    item (its own, the runeword's, its sockets'), the second is the value of the first list that has the
    stat, which is the base's own list when its superior row gives dmg%. So [282, 20] on a superior
    Infinity is the superior's 20 and the runeword's 262; in the game both lists carry the same value in
    max % and min %, so the item gets 20/20 and 262/262. Done only when both parts are in their rows'
    ranges; otherwise the superior dmg% stays in the runeword's list and its roll locked, as before.
    Returns (own stats, runeword stats, merged without them, the two props now dealt with)."""
    from . import itemedit as ie

    sup = [p for p in own_props if p.code.lower() == "dmg%"]
    rw = [p for p in rw_props if p.code.lower() == "dmg%"]
    if len(sup) != 1 or len(rw) != 1:
        return {}, {}, merged, []
    mx, mn, _ = tooltip._ENHANCED
    kx, kn = (t.stat(mx).id, 0), (t.stat(mn).id, 0)
    total, second = merged.get(kx, 0), merged.get(kn, 0)
    s, r = second, total - second
    if not (sup[0].lo <= s <= sup[0].hi and rw[0].lo <= r <= rw[0].hi):
        return (
            {},
            {},
            merged,
            sup,
        )  # cannot be told apart: the superior's dmg% does not move
    a, b = (
        ie._contrib(t, sup[0], bdef, is_weapon, s, ilvl),
        ie._contrib(t, rw[0], bdef, is_weapon, r, ilvl),
    )
    if set(a) != {kx, kn} or set(b) != {kx, kn}:
        return {}, {}, merged, sup
    return a, b, {k: v for k, v in merged.items() if k not in (kx, kn)}, sup + rw


def _affix_names(t: Tables, suffix: bool) -> dict[str, list[int]]:
    """{shown name and Name key: row ids} of the magic prefixes or suffixes, made once per Tables.
    The armory names a magic affix by its MagicPrefix/MagicSuffix Name key ("of Substinence"),
    which the string tables can show as other text ("of Sustenance"), so both find the id."""
    cache = t.__dict__.setdefault("_armory_affix_names", {})
    if suffix not in cache:
        rows = t.magic_suffixes if suffix else t.magic_prefixes
        out: dict[str, list[int]] = {}
        for i in range(1, len(rows)):
            row = t.magic_affix(suffix, i)
            keys = [tooltip.clean(t.magic_affix_name(suffix, i))]
            if row is not None:
                keys.append(tooltip.clean(row["Name"].strip()))
            for n in keys:
                if n and i not in out.setdefault(n, []):
                    out[n].append(i)
        cache[suffix] = out
    return cache[suffix]


def _magic_split(name: str, bases: list[str]) -> tuple[str, str] | None:
    """(prefix, suffix) text of a magic item's name around the first of `bases` it holds as a whole
    phrase, None when none does. The name's start and end are tried before its middle: a base's own
    first word can also be a prefix on it ("Russet Armor of the Whale" is ("", "of the Whale"),
    "Russet Russet Armor" is ("Russet", ""))."""
    for b in bases:
        if name == b:
            return "", ""
        if name.startswith(b + " "):
            return "", name[len(b) + 1 :].strip()
        if name.endswith(" " + b):
            return name[: -len(b) - 1].strip(), ""
        if f" {b} " in name:
            pre, suf = name.split(f" {b} ", 1)
            return pre.strip(), suf.strip()
    return None


def _magic_row(
    t: Tables,
    suffix: bool,
    rows: list[int],
    code: str,
    ilvl: int,
    stats: dict,
    bdef,
    is_weapon: bool,
    corrupted: set,
    hints: dict,
) -> int:
    """Of the MagicPrefix/MagicSuffix rows with the item's affix name, the one PD2 can roll on it and
    whose stats the item has, best fitting: all in range, then how many are, then how many match the
    armory's shown range, then how many it gives, then in its affix level window, then the first. 0
    when none can (never a row that cannot roll on the base or gives none of the item's stats). The
    affix level window is not required: an older season's item may have rolled under other levels, but
    a row outside it must pass every other check (affix_ok stops at the first failing one)."""
    from . import affixmatch, forge  # forge (which affixmatch uses) imports this module

    best, best_key = 0, None
    for idx in rows:
        row = t.magic_affix(suffix, idx) or {}
        why = forge.affix_ok(t, suffix, idx, code, ilvl, 4)
        off = why is not None and why.startswith(affixmatch._LEVEL_REASONS)
        if why is not None and not off:
            continue
        if (
            off
            and forge._affix_row_ok(
                t, {**row, "level": "0", "maxlevel": ""}, code, ilvl, 4
            )
            is not None
        ):
            continue
        try:
            props = forge._affix_props(t, row, "m", "affix")
        except forge.ForgeError:
            continue
        rng = affixmatch._ranges(t, props, bdef, is_weapon, ilvl)
        if not rng or affixmatch._lacks(t, rng, stats):
            continue
        present = [(k, r) for k, r in rng.items() if k in stats]
        if not present:
            continue
        in_range = sum(
            1
            for k, (lo, hi) in present
            if ((lo <= stats[k] or lo <= 0) if k in corrupted else lo <= stats[k] <= hi)
        )
        hinted = sum(1 for k, r in present if hints.get(k) == r)
        key = (
            int(in_range == len(present)),
            in_range,
            hinted,
            len(present),
            int(not off),
            -idx,
        )
        if best_key is None or key > best_key:
            best, best_key = idx, key
    return best


def _int0(v) -> int:
    try:
        return int(str(v).strip()) if v is not None and str(v).strip() else 0
    except ValueError:
        return 0


def _magic_ids(
    t: Tables, a: dict, code: str, ilvl: int, stats: dict, bdef, is_weapon, notes: list
) -> tuple[int, int]:
    """Magic prefix and suffix row ids from the item's name "<prefix> <base> <suffix>", split around
    its base's name (the armory's, else the installed tables'), so a base whose first word is also a
    prefix ("Large" Charm, "Russet" Armor) is not taken for one. Without a base name in it (an install
    without the base string tables, an armory answer without one): the longest prefix name it starts
    with and suffix name it ends with that has a row fitting the item (`_magic_row`)."""
    from . import affixmatch  # forge (which affixmatch uses) imports this module

    name = tooltip.clean(str(a.get("name") or "")).strip()
    bases = []
    if isinstance(a.get("base"), dict) and a["base"].get("name"):
        bases.append(tooltip.clean(str(a["base"]["name"])).strip())
    own = tooltip.clean(t.item_name(code)).strip()
    if own not in bases:
        bases.append(own)
    bases = [b for b in bases if b]
    split = _magic_split(name, bases)
    corrupted, hints = affixmatch.stat_hints(
        a.get("modifiers") or [],
        lambda m: _mod_stats(t, m, bdef, is_weapon, 90, []).keys(),
    )
    out = []
    for suffix in (False, True):
        names = _affix_names(t, suffix)
        if split is not None:
            part = split[1] if suffix else split[0]
            tried = [part] if part else []
        else:
            tried = sorted(
                (
                    n
                    for n in names
                    if (name.endswith(" " + n) if suffix else name.startswith(n + " "))
                ),
                key=len,
                reverse=True,
            )
        idx = 0
        for n in tried:
            idx = _magic_row(
                t,
                suffix,
                names.get(n, []),
                code,
                ilvl,
                stats,
                bdef,
                is_weapon,
                corrupted,
                hints,
            )
            if idx:
                break
        out.append(idx)
    if not any(out) and bases and name not in bases:
        notes.append(
            "its magic prefix and suffix are not in the installed tables; the item is shown "
            "without them (its stats are kept)"
        )
    return out[0], out[1]


def _rare_names(t: Tables, code: str, p: dict | None = None) -> tuple[int, int, bool]:
    """The armory does not give a rare or crafted item's own name, only its base. pd2.tools' copy of an
    older armory answer may (D320.1): its prefix_id and suffix_id are taken when the installed tables
    have the rows and the base may carry them (`forge.rare_names`, the game's itype/etype rule).
    Otherwise the default (DECISIONS 70): the first RarePrefix and the first RareSuffix row the base can
    have (the first rows overall, "Beast Bite", are for weapons and never on a ring). The item editor's
    `rare_name` change sets another one. (prefix id, suffix id, from pd2.tools)"""
    from . import forge as fg

    pre, suf = fg.rare_names(t, code)
    rare = (
        p.get("rare") if isinstance(p, dict) and isinstance(p.get("rare"), dict) else {}
    )
    nm = rare.get("name") if isinstance(rare.get("name"), dict) else {}
    pi, si = nm.get("prefix_id"), nm.get("suffix_id")
    if (
        _isint(pi)
        and _isint(si)
        and pi in pre
        and si in suf
        and pi <= 255
        and si <= 255
    ):
        return pi, si, True
    if not pre or not suf or pre[0] > 255 or suf[0] > 255:
        raise Gap("the installed tables have no rare name for this base")
    return pre[0], suf[0], False


def _pt_affix_ids(p: dict | None) -> tuple[list[int], list[int]] | None:
    """pd2.tools' six affix ids as (prefixes, suffixes): the save's order, prefix and suffix in turn
    (337 old-season rares, 2026-11-21: even places are MagicPrefix rows, odd MagicSuffix); an empty
    place is false or 0."""
    rare = (
        p.get("rare") if isinstance(p, dict) and isinstance(p.get("rare"), dict) else {}
    )
    aff = rare.get("affixes")
    if not isinstance(aff, list) or len(aff) != 6:
        return None
    if any(not (v is False or v is None or (_isint(v) and 0 <= v < 2048)) for v in aff):
        return None
    pre = [v for v in aff[0::2] if _isint(v) and v > 0]
    suf = [v for v in aff[1::2] if _isint(v) and v > 0]
    return pre, suf


def _rare_affixes(
    ctx: "Ctx",
    a: dict,
    code: str,
    ilvl: int,
    q: int,
    stats: dict,
    children: list,
    bdef,
    is_weapon: bool,
    notes: list,
    p: dict | None = None,
) -> tuple[list[int], list[int], bool]:
    """A rare or crafted item's prefix and suffix ids. The game takes the level requirement from them.
    pd2.tools' ids (D320.1) when the installed rows confirm them (`affixmatch.check`); otherwise worked
    out from its stats (`affixmatch.match`, DECISIONS 61): the armory does not give them.
    (prefixes, suffixes, from pd2.tools)"""
    from . import affixmatch  # forge (which affixmatch uses) imports this module

    t = ctx.t
    mods = a.get("modifiers") or []
    corrupted, hints = affixmatch.stat_hints(
        mods, lambda m: _mod_stats(t, m, bdef, is_weapon, ctx.level, []).keys()
    )
    req = a.get("requirements") if isinstance(a.get("requirements"), dict) else {}
    want = (
        req.get("level")
        if isinstance(req.get("level"), int) and not isinstance(req.get("level"), bool)
        else None
    )
    cid = (
        CLASS_CODES.index(ctx.player_class) if ctx.player_class in CLASS_CODES else None
    )
    child_req = max([0] + [c.requirements(t, cid).get("level", 0) for c in children])
    other = affixmatch.other_requirement(t, code, stats, child_req, ctx.player_class)
    auto = a.get("class_specifics")
    auto = (
        auto
        if isinstance(auto, int) and not isinstance(auto, bool) and 0 < auto < 2048
        else 0
    )
    fixed = affixmatch.automagic_piece(t, auto, code, ilvl)
    if (
        fixed is not None and q == 6
    ):  # rares count it, crafted items do not (ITEMS_GetRequiredLevel)
        other = (max(other[0], fixed.req(ctx.player_class)), other[1])
    corr = affixmatch.corruption_piece(
        t,
        code,
        q,
        ilvl,
        bool(a.get("is_ethereal")),
        stats,
        a.get("socket_count") if isinstance(a.get("socket_count"), int) else 0,
    )
    if (
        corr is not None
    ):  # what the corruption gives is not an affix's (its requirement is 0)
        fixed = corr if fixed is None else affixmatch.join(fixed, corr)
    des = affixmatch.desecration_piece(t, code, ilvl, stats)
    if des is not None:  # nor what a desecration gives (D288.1)
        fixed = des if fixed is None else affixmatch.join(fixed, des)
    given = _pt_affix_ids(p)
    if given is not None:
        ok, ctx.last_affix_check = affixmatch.check(
            t,
            code,
            ilvl,
            q,
            stats,
            given[0],
            given[1],
            ethereal=bool(a.get("is_ethereal")),
            corrupted=corrupted,
            armory_req=want,
            other_req=other,
            player_class=ctx.player_class,
            fixed=fixed,
        )
        if ok is not None:
            return ok.prefixes, ok.suffixes, True
    r = affixmatch.match(
        t,
        code,
        ilvl,
        q,
        stats,
        ethereal=bool(a.get("is_ethereal")),
        corrupted=corrupted,
        hints=hints,
        armory_req=want,
        other_req=other,
        player_class=ctx.player_class,
        fixed=fixed,
    )
    if r is None:
        notes.append(
            "its affix ids are not in the armory and no set of affixes in the installed tables "
            "explains its stats, so it has none and its level requirement comes from the base "
            "and the stats only"
        )
        return [], [], False
    names = [tooltip.clean(t.magic_affix_name(False, i)) for i in r.prefixes] + [
        tooltip.clean(t.magic_affix_name(True, i)) for i in r.suffixes
    ]
    line = f"its affixes are not in the armory; worked out from its stats as {', '.join(names)}"
    if r.req_matches:
        line += f" (level requirement {r.levelreq}, as the armory shows)"
    elif want is not None:
        line += (
            f"; no set of affixes in the installed tables gives the armory's level requirement "
            f"{want}, the closest gives {r.levelreq} (armory on another patch?)"
        )
    else:
        line += f" (level requirement {r.levelreq})"
    if r.unexplained:
        line += f"; {len(r.unexplained)} of its stats come from no affix of this build"
    notes.append(line)
    return r.prefixes, r.suffixes, False


# ---------------------------------------------------------------- one item


class Ctx:
    def __init__(
        self,
        t: Tables,
        rnd: random.Random,
        level: int | None,
        player_class: str = "",
        pt: dict | None = None,
    ):
        self.t, self.rnd, self.level = t, rnd, level
        self.player_class = player_class  # CLASS_CODES code; "" for the mercenary
        self.changed: list[dict] = []
        self.pt = (
            pt if pt is not None else {}
        )  # pd2.tools' items by id (_pt_index), D320.1
        self.pt_used: list[dict] = []  # {item, where, took: [...]}
        self.pt_stale: list[str] = []  # items whose copy is not the same item any more
        self.last_affix_check = ""

    def note(self, a: dict, where: str, notes: list) -> None:
        """An item's caveats as one line (D320.1); several calls for one item are joined in `convert`."""
        notes = list(dict.fromkeys(n for n in notes if n))
        if notes:
            self.changed.append(
                {
                    "item": _label(a),
                    "where": where,
                    "note": "; ".join(notes),
                    "_k": a.get("_k", id(a)),
                }
            )

    def pt_item(self, a: dict) -> dict | None:
        """pd2.tools' copy of armory item `a`, if it has one and it is still the same item."""
        p = self.pt.get(a.get("id")) if _isint(a.get("id")) else None
        return p if p is not None and _pt_same(a, p) else None


def _label(a: dict) -> str:
    n = str(a.get("name") or a.get("base_code") or "item")
    if a.get("is_ethereal") and "ethereal" not in n.lower():
        n += " (ethereal)"
    return n


def build(ctx: Ctx, a: dict, where: str) -> Item:
    """One armory item (with its socketed items) as an Item in the current format. Gap if it
    cannot be built faithfully."""
    t = ctx.t
    if not isinstance(a, dict):
        raise Gap("not an item")
    if a.get("is_ear"):
        raise Gap("ears are not imported")
    code = str(a.get("base_code") or "").strip()
    bdef = t.item(code)
    if bdef is None:
        raise Gap(
            f"item code {code!r} is not in the installed build (armory on another patch?)"
        )
    notes: list[str] = []
    socketed = a.get("socketed") if isinstance(a.get("socketed"), list) else []
    if a.get("is_simple") or bdef.compactsave and not a.get("quality"):
        if socketed:
            raise Gap("a simple item with socketed items")
        try:
            it = build_item(t, code, guid=ctx.rnd.getrandbits(32))
        except ValueError as e:
            raise Gap(str(e)) from None
        return it
    children = []
    for i, ch in enumerate(socketed):
        try:
            c = build(ctx, ch, f"socket {i + 1} of {_label(a)}")
        except Gap as e:
            raise Gap(
                f"its socketed {_label(ch) if isinstance(ch, dict) else 'item'} cannot be "
                f"converted ({e})"
            ) from None
        c.set_position(MODE_SOCKET, 0, i, 0, 0)
        children.append(c)
    is_weapon = t.is_type(code, "weap")
    q = (
        (a.get("quality") or {}).get("id")
        if isinstance(a.get("quality"), dict)
        else None
    )
    if q not in (1, 2, 3, 4, 5, 6, 7, 8):
        raise Gap(f"item quality {a.get('quality')!r} is not understood")
    # a socketed item's stats as they stand in the parent: a jewel's own, a gem's or rune's as the
    # armory lists them for this parent (what Gems.txt gives it there)
    pt = ctx.pt_item(a)
    if pt is None and _isint(a.get("id")) and a.get("id") in ctx.pt:
        ctx.pt_stale.append(_label(a))
    took: list[str] = []
    fam = _with_exact_poison(ctx, [a] + [c for c in socketed if isinstance(c, dict)])
    if any(m.get("exact") for m in fam[0]):
        took.append("poison")
    stats = _own_stats(t, fam[0], fam[1:], bdef, is_weapon, ctx.level, notes)

    flags = _template_flags(
        False, socketed=bool(a.get("is_socketed") or a.get("socket_count"))
    )
    if a.get("is_identified") is False:
        flags &= ~(1 << FLAG_IDENTIFIED)
    if a.get("is_ethereal"):
        flags |= 1 << FLAG_ETHEREAL
    pers = a.get("personalization")
    if isinstance(pers, list):
        pers = "".join(str(c) for c in pers)
    if a.get("is_personalized") and pers:
        if not re.fullmatch(r"[A-Za-z_-]{1,15}", pers):
            raise Gap("the personalized name has characters a save cannot hold")
        flags |= 1 << FLAG_PERSONALIZED
    else:
        pers = ""
    rw_id = None
    rw_stats: dict = {}
    if a.get("is_runeword"):
        rw_id = _runeword_id(t, a, code)
        flags |= 1 << FLAG_RUNEWORD
        rw_stats, stats = (
            stats,
            {},
        )  # all of it in the runeword's list (the game adds both lists) ...
        # ... except the base's own superior bonus and automagic affix, which the game keeps in the
        # item's own list (DECISIONS 61), and its corruption, made on the base first (D1149.1)
        stats, rw_stats = _base_part(
            t, a, code, rw_id, rw_stats, bdef, is_weapon, notes
        )

    cols = column_set(ITEM_VERSION)
    w = BitWriter()
    w.write_bytes(ITEM_HEADER)
    w.write(flags, 32)
    w.write(ITEM_VERSION, 10)
    w.write(0, 3)
    w.write(0, 4)
    w.write(0, 4)
    w.write(0, 4)
    w.write(PAGE_INVENTORY, 3)
    w.write_bytes(code.ljust(4).encode("latin-1")[:4])
    w.write(len(children), 3)
    w.write(ctx.rnd.getrandbits(32), 32)
    ilvl = a.get("item_level")
    if not isinstance(ilvl, int) or isinstance(ilvl, bool) or not 1 <= ilvl <= 127:
        raise Gap(f"item level {ilvl!r} does not fit")
    w.write(ilvl, 7)
    w.write(q, 4)
    gfx = a.get("graphic_id")
    ntype = _int0(t.type_row.get(bdef.type.strip(), {}).get("VarInvGfx"))
    if isinstance(gfx, int) and not isinstance(gfx, bool) and 0 <= gfx < 8:
        w.write(1, 1)
        w.write(gfx, 3)
    elif (
        ntype > 0
    ):  # the game always writes a picture id for these types (rings, charms, jewels)
        w.write(1, 1)
        w.write(0, 3)
    else:
        w.write(0, 1)
    auto = a.get("class_specifics")
    if isinstance(auto, int) and not isinstance(auto, bool) and 0 <= auto < 2048:
        w.write(1, 1)
        w.write(auto, 11)
    else:
        w.write(0, 1)
    if q in (
        1,
        3,
    ):  # the QualityItems / LowQualityItems row is the armory's quality sub_id
        sub = (
            (a.get("quality") or {}).get("sub_id")
            if isinstance(a.get("quality"), dict)
            else None
        )
        w.write(
            sub
            if isinstance(sub, int) and not isinstance(sub, bool) and 0 <= sub < 8
            else 0,
            3,
        )
    elif q == 2:
        if t.is_type(code, "char"):
            raise Gap("a normal-quality charm")
        if t.is_type(code, "body") and not t.is_type(code, "play"):
            w.write(0, 10)
        if t.is_type(code, "scro") or t.is_type(code, "book"):
            w.write(0, 5)
    elif q == 4:
        pre, suf = _magic_ids(t, a, code, ilvl, stats, bdef, is_weapon, notes)
        w.write(pre, 11)
        w.write(suf, 11)
    elif q in (6, 8):
        n1, n2, name_pt = _rare_names(t, code, pt)
        w.write(n1, 8)
        w.write(n2, 8)
        ctx.last_affix_check = ""
        pre, suf, aff_pt = _rare_affixes(
            ctx, a, code, ilvl, q, stats, children, bdef, is_weapon, notes, pt
        )
        if ctx.last_affix_check and not aff_pt:
            notes.append(f"pd2.tools' affix ids were not used: {ctx.last_affix_check}")
        took += (["rare name"] if name_pt else []) + (["affixes"] if aff_pt else [])
        for i in range(3):
            for ids in (pre, suf):
                if i < len(ids):
                    w.write(1, 1)
                    w.write(ids[i], 11)
                else:
                    w.write(0, 1)
        if not name_pt:
            notes.append(
                f"its {'crafted' if q == 8 else 'rare'} name is not in the armory, so it is named "
                f'"{tooltip.clean(t.rare_name(n1))} {tooltip.clean(t.rare_name(n2))}" (the first name '
                "its base can have; change it with the item editor's rare name)"
            )
    elif q == 5:
        set_id = _set_id(t, a, code, stats, bdef, is_weapon, notes)
        w.write(set_id, 12)
    elif q == 7:
        w.write(_unique_id(t, a, code, stats, bdef, is_weapon, notes), 12)
    if rw_id is not None:
        w.write(rw_id, 16)
    if pers:
        for ch in pers:
            w.write(ord(ch), 7)
        w.write(0, 7)
    w.write(0, 1)  # no realm data
    if t.is_type(code, "armo") or is_weapon:
        if t.is_type(code, "armo"):
            dfn = a.get("defense") if isinstance(a.get("defense"), dict) else {}
            ac = dfn.get("base")
            if not isinstance(ac, int) or isinstance(ac, bool):
                raise Gap("armor without a defense value")
            bits, add, _ = _widths(t, STAT_ARMORCLASS, cols)
            if not 0 <= ac + add < (1 << bits):
                raise Gap(f"defense {ac} does not fit")
            w.write(ac + add, bits)
        # The game writes max durability and, only when it is not 0, the current one (D2MOO Items.cpp
        # serializer). The armory gives {"maximum": 0} and no current for bases without durability
        # (Phase Blade: Azurewrath). A value it leaves out is the base's full durability, as the game
        # makes the item (ethereal too: PD2 keeps it full, items.base_max_durability, D296.1), and the report
        # says so.
        dur = a.get("durability") if isinstance(a.get("durability"), dict) else {}
        isint = lambda x: isinstance(x, int) and not isinstance(x, bool)  # noqa: E731
        mx, cur = dur.get("maximum"), dur.get("current")
        if not isint(mx):
            mx = base_max_durability(bdef, bool(a.get("is_ethereal")))
            if mx:
                notes.append(
                    f"no durability in the armory; set to the base's full {mx}"
                )
        if mx and not isint(cur):
            cur = mx
            notes.append(
                f"no current durability in the armory; set to its maximum {mx}"
            )
        bits, add, _ = _widths(t, STAT_MAXDURABILITY, cols)
        if not 0 <= mx + add < (1 << bits):
            raise Gap(f"durability {mx} does not fit")
        w.write(mx + add, bits)
        if mx:
            bits, add, _ = _widths(t, STAT_DURABILITY, cols)
            if not 0 <= cur + add < (1 << bits):
                raise Gap(f"durability {cur} does not fit")
            w.write(cur + add, bits)
    if bdef.stackable:
        qty = a.get("quantity")
        if not isinstance(qty, int) or isinstance(qty, bool):
            qty = 1
            notes.append("no quantity in the armory; set to 1")
        if not 0 <= qty < 512:
            raise Gap(f"quantity {qty} does not fit")
        w.write(qty, 9)
    if flags & (1 << 11):
        n = a.get("socket_count")
        n = n if isinstance(n, int) and not isinstance(n, bool) else len(children)
        bits = _widths(t, STAT_NUMSOCKETS, cols)[0]
        if not len(children) <= n < (1 << bits):
            raise Gap(f"{n} sockets does not fit")
        w.write(n, bits)
    bonus_lists: list[dict] = []
    if q == 5:
        bonus_lists = _set_bonuses(t, set_id, bdef, is_weapon, ilvl, notes)
        mask = 0
        for i, lst in enumerate(bonus_lists):
            if lst:
                mask |= 1 << i
        w.write(mask, 5)
    _write_stats(w, t, stats)
    for lst in bonus_lists:
        if lst:
            _write_stats(w, t, lst)
    if rw_id is not None:
        _write_stats(w, t, rw_stats)
    w.align()
    raw = w.getvalue()
    data = raw + b"".join(c.to_bytes() for c in children)
    try:
        it, end = parse_item(data, 0, t)
    except (ItemParseError, EOFError) as e:
        raise Gap(f"the built item does not read back ({e})") from None
    if end != len(data):
        raise Gap("the built item does not read back to its own length")
    ctx.note(a, where, notes)
    if took:
        ctx.pt_used.append(
            {"item": _label(a), "where": where, "took": took, "_k": a.get("_k", id(a))}
        )
    return it


def _set_bonuses(
    t: Tables, set_id: int, bdef, is_weapon: bool, ilvl: int, notes: list
) -> list[dict]:
    """A set item's own partial-set bonus lists (SetItems.txt aprop1-5 a/b). The armory does not show
    them (checked: Natalya's Totem's +20 energy and Trang-Oul's Claws' Meteor charges are missing from
    their armory modifiers), so they come from the table, built as the forge builds them (forge.Prop):
    fixed values as they are (func 15/16's min and max damage ends), a rolled range at its perfect value
    (the forge's default, DECISIONS 44; func 17's roll cut to its stat's save width), skill levels and
    charges from the item level where the row leaves them to it (func 11/19), reported; the item editor
    can change a roll (itemedit.read_rolls solves these lists with the same Props)."""
    from . import forge as fg

    row = t.sets[set_id] if 0 <= set_id < len(t.sets) else {}
    out: list[dict] = []
    for n in range(1, 6):
        lst: dict = {}
        for ab in ("a", "b"):
            pc = row.get(f"aprop{n}{ab}", "").strip()
            # a `*` code is commented out (forge._row_props)
            if not pc or pc.startswith("*"):
                continue
            lo, hi = _int0(row.get(f"amin{n}{ab}")), _int0(row.get(f"amax{n}{ab}"))
            par_raw = row.get(f"apar{n}{ab}", "").strip()
            if _par(t, par_raw) is None:  # a number or a skill given by name
                notes.append(f"set bonus {pc} ({par_raw}) left out: skill not found")
                continue
            try:
                p = fg.Prop(t, pc, par_raw, lo, hi, f"b{n}{ab}", "set bonus")
                added: dict = {}
                p.stats(t, bdef, is_weapon, None, ilvl, added, {})
            except fg.ForgeError as e:
                notes.append(f"set bonus {pc} {lo}-{hi} left out: {e}")
                continue
            added = {k: v for k, v in added.items() if v}
            if not added:
                notes.append(
                    f"set bonus {pc} left out: this build's property is not understood here"
                )
                continue
            if p.rolls():
                notes.append(
                    f"set bonus {pc} {p.lo}-{p.hi}: the armory does not show its roll, so it is the "
                    f"perfect {p.perfect} (the forge's default; the item editor can set it)"
                )
            for k, v in added.items():
                lst[k] = lst.get(k, 0) + v
        out.append(lst)
    return out


# ---------------------------------------------------------------- the character


def _set_raw_clamped(ch: Character, stat: str, raw: int) -> None:
    sdef = ch.tables.stat(stat)
    if sdef is not None:
        raw = min(max(raw, 0), (1 << sdef.csv_bits) - 1)
    else:
        raw = max(raw, 0)
    ch._set_raw(stat, raw)


def _quest_rewards(ch: Character) -> None:
    """D381.1: the quest rewards that change the sheet and that the armory cannot show, in every
    difficulty, as the game leaves them: The Golden Bird done with its Potion of Life drunk (+20 base
    life each, test_vitals) and Prison of Ice done with Malah's scroll read (the sheet and the game add
    10 to every resistance per difficulty from that word, A5Q3.cpp). The other quests stay not started."""
    for d in range(len(DIFFICULTIES)):
        ch.set_quest_state(d, *GOLDEN_BIRD, "done")
        ch.set_quest_state(d, *PRISON_OF_ICE, "done", {"scroll": "read"})
        raw = ch._raw("maxhp") + POTION_OF_LIFE_RAW
        _set_raw_clamped(ch, "maxhp", raw)
        _set_raw_clamped(ch, "hitpoints", raw)


def _unlisted_skills(
    t: Tables, src: dict, ch: Character, cid: int, level: int, report: dict
) -> None:
    """Put back the skill points of class skills the armory does not list (Barbarian Split Throw):
    its sheet gives every other skill and the unspent points, so what a level gives and the sheet does
    not hold is in the unlisted skill. That is a sum, not a guess; with two or more unlisted skills it
    is not known which holds them, so the points are added to spend. No skill list, no unlisted skill
    on the tree, or nothing missing: nothing changes."""
    slots = t.class_skills(cid)[: len(ch.skills)]
    listed = {
        s.get("id")
        for s in src.get("skills") or []
        if isinstance(s, dict)
        and isinstance(s.get("id"), int)
        and not isinstance(s.get("id"), bool)
    }
    if not listed & {sid for sid, _ in slots}:
        return
    tree = t.skill_tree(cid)["skills"]
    unlisted = [
        sid for sid, _ in slots if sid not in listed and tree.get(sid, {}).get("page")
    ]
    short = (level - 1) - sum(ch.skills) - int(ch.get_stat("newskills"))
    if not unlisted or short <= 0:
        return
    sdef = t.stat("newskills")
    top = ((1 << sdef.csv_bits) - 1) >> sdef.val_shift if sdef is not None else 255
    names = [tooltip.clean(t.skill_name(sid)).strip() for sid in unlisted]
    head = f"This character holds {short} fewer skill points than level {level} gives"
    if len(unlisted) == 1:
        sid, name = unlisted[0], names[0]
        raw = str(t.skills.get(sid, {}).get("maxlvl", "")).strip()
        maxlvl = int(raw) if raw.isdigit() and int(raw) > 0 else 20
        put = min(short, maxlvl, 99)
        ch.set_skill(sid, put)
        rest = short - put
        note = (
            f"The PD2 armory does not list {name}. {head}, so they are in it: {name} is set "
            f"to {put}"
        )
        if rest:
            note += f", its most, and the other {rest} are added to the skill points to spend"
        note += (
            ". Any more it had there came from quests: they are among the skill points to "
            "spend when quests are set done."
        )
    else:
        rest = short
        shown = ", ".join(names[:-1]) + f" or {names[-1]}"
        note = (
            f"The PD2 armory does not list {shown}. {head}; which of these skills holds them "
            f"is not known, so the {short} are added to the skill points to spend."
        )
    if rest:
        ch.set_stat("newskills", min(int(ch.get_stat("newskills")) + rest, top))
    report["notes"].append(note)


def convert(
    t: Tables,
    data: dict,
    base: Character,
    name: str,
    seed: str = "",
    pd2tools: dict | None = None,
) -> tuple[Character, dict]:
    """Fill `base` (a fresh level-1 character of the armory's class, from the template) with the
    armory character. Returns (character, report). `pd2tools`: what the bot host got from pd2.tools for
    the same name (D320.1: {"status", "message", "season", "updated", "items", "mercenary"}), or None;
    it only replaces defaults on items it is checked to be, never adds, drops or changes an item."""
    if not isinstance(data, dict) or not isinstance(data.get("character"), dict):
        raise ArmoryDataError("no character in the armory data")
    src = data["character"]
    cls = src.get("class") if isinstance(src.get("class"), dict) else {}
    cid = cls.get("id")
    if not isinstance(cid, int) or not 0 <= cid < len(CLASSES):
        raise ArmoryDataError(f"unknown class {cls!r}")
    if base.class_id != cid:
        raise ArmoryDataError("the base character is not of the armory's class")
    level = src.get("level")
    if not isinstance(level, int) or not 1 <= level <= t.max_level():
        raise ArmoryDataError(f"level {level!r} is out of range")
    rnd = random.Random(_seed(data, seed))
    data = _today_names(data)  # after the seed: other items roll as before
    ch = base
    ch.name = name
    report: dict = {
        "gaps": [],
        "changed": [],
        "notes": list(NOTES),
        "counts": {
            "equipped": 0,
            "inventory": 0,
            "stash": 0,
            "socketed": 0,
            "mercenary": 0,
            "skipped": 0,
        },
    }
    st = src.get("status") if isinstance(src.get("status"), dict) else {}
    report["source"] = {
        "name": src.get("name"),
        "class": CLASSES[cid],
        "level": level,
        "ladder": bool(st.get("is_ladder")),
        "hardcore": bool(st.get("is_hardcore")),
    }
    ch.prefix[OFF_STATUS] = (
        ch.prefix[OFF_STATUS] & ~(STATUS_HARDCORE | STATUS_DIED | STATUS_LADDER)
    ) | STATUS_EXPANSION

    # level, experience, attributes, points, gold
    old_level = ch.level
    ch.set_level(level, grant_points=False)
    ch.set_stat("statpts", 0)
    ch.set_stat("newskills", 0)
    cs = t.charstat(cid)
    if level > old_level:
        gained = level - old_level
        for cur, mx, col in (
            ("hitpoints", "maxhp", "LifePerLevel"),
            ("mana", "maxmana", "ManaPerLevel"),
            ("stamina", "maxstamina", "StaminaPerLevel"),
        ):
            delta = (gained * int(cs.get(col, "0") or 0)) << 6
            _set_raw_clamped(ch, mx, ch._raw(mx) + delta)
            _set_raw_clamped(ch, cur, ch._raw(cur) + delta)
    exp = src.get("experience")
    if isinstance(exp, int) and not isinstance(exp, bool):
        exp &= 0xFFFFFFFF  # the armory shows the 32-bit value signed (-1199648831 at level 97)
        lo = t.exp_for_level(level)
        hi = t.exp_for_level(level + 1) if level < t.max_level() else 1 << 32
        if lo <= exp < hi:
            ch.set_stat("experience", exp)
        else:
            report["notes"].append(
                f"Experience {exp} is outside level {level}'s range in this build; "
                "set to the start of the level."
            )
    attrs = src.get("attributes") if isinstance(src.get("attributes"), dict) else {}
    per = {
        "vitality": (
            ("maxhp", "hitpoints", "LifePerVitality"),
            ("maxstamina", "stamina", "StaminaPerVitality"),
        ),
        "energy": (("maxmana", "mana", "ManaPerMagic"),),
    }
    for stat, col in (
        ("strength", "str"),
        ("dexterity", "dex"),
        ("vitality", "vit"),
        ("energy", "int"),
    ):
        v = attrs.get(stat)
        if not isinstance(v, int) or isinstance(v, bool):
            report["notes"].append(
                f"No {stat} in the armory; the class's base value is kept."
            )
            continue
        try:
            ch.set_stat(stat, v)
        except ValueError:
            report["notes"].append(
                f"{stat.capitalize()} {v} does not fit; the class's base value is kept."
            )
            continue
        added = v - int(cs[col])
        for mx, cur, pcol in per.get(stat, ()):
            raw = ch._raw(mx) + ((added * int(cs.get(pcol, "0") or 0)) << 6)
            _set_raw_clamped(ch, mx, raw)
            _set_raw_clamped(ch, cur, raw)
    _quest_rewards(ch)
    pts = src.get("points") if isinstance(src.get("points"), dict) else {}
    for key, stat in (("stat", "statpts"), ("skill", "newskills")):
        v = pts.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            sdef = t.stat(stat)
            top = (
                ((1 << sdef.csv_bits) - 1) >> sdef.val_shift if sdef is not None else v
            )
            if v > top:
                report["notes"].append(
                    f"Unspent {key} points {v} exceed the save limit of {top}; clamped to {top}."
                )
                v = top
            ch.set_stat(stat, v)
    gold = src.get("gold") if isinstance(src.get("gold"), dict) else {}
    v = gold.get("character")
    if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        try:
            ch.set_stat("gold", v)
        except ValueError:
            report["notes"].append(f"Character gold {v} does not fit; left at 0.")
    # Stash gold is not the character file's (D522.2): PD2 replaces goldbank with the shared stash's gold
    # when it loads a character, so a value written here would never be seen, and putting it in the
    # shared stash would overwrite the owner's own.
    v = gold.get("stash")
    if isinstance(v, int) and not isinstance(v, bool) and v > 0:
        report["notes"].append(
            f"Stash gold {v:,} left out: PD2 keeps stash gold in the shared stash, "
            "not in the character, so the character uses your shared stash's gold."
        )

    # skills (hard points)
    known = {sid for sid, _ in t.class_skills(cid)[: len(ch.skills)]}
    for s in src.get("skills") or []:
        if not isinstance(s, dict):
            continue
        sid, pts_ = s.get("id"), s.get("level")
        if not isinstance(pts_, int) or isinstance(pts_, bool) or pts_ <= 0:
            continue
        if sid not in known:
            report["notes"].append(
                f"Skill {s.get('name') or sid} ({pts_} points) is not a "
                f"{CLASSES[cid]} skill in this build; left out."
            )
            continue
        ch.set_skill(sid, min(pts_, 99))
    _unlisted_skills(t, src, ch, cid, level, report)

    # items
    pt_idx = (
        _pt_index(pd2tools)
        if isinstance(pd2tools, dict) and pd2tools.get("status") == "ok"
        else {}
    )
    ctx = Ctx(t, rnd, level, CLASS_CODES[cid], pt_idx)
    items: list[Item] = []
    used_slots: set[int] = set()
    grid_w, grid_h = t.grid(PAGE_INVENTORY, cid)
    taken: set[tuple[int, int]] = set()
    stored: list[tuple[Item, dict, str]] = []
    for a in data.get("items") or []:
        where = _where(a)
        try:
            it = build(ctx, a, where)
        except Gap as e:
            report["gaps"].append(
                {
                    "item": _label(a) if isinstance(a, dict) else "item",
                    "where": where,
                    "reason": str(e),
                }
            )
            continue
        loc = a.get("location") or {}
        if loc.get("storage_id") == EQUIPPED and loc.get("zone") != "Stored":
            slot = loc.get("equipment_id")
            if not isinstance(slot, int) or not 1 <= slot <= 12 or slot in used_slots:
                # never dropped: it goes where a stored item goes (gamecheck: one item per slot)
                ctx.note(
                    a,
                    where,
                    [
                        "its equipment slot is unknown or taken twice; put in the "
                        "inventory (or the stash) instead"
                    ],
                )
                stored.append(
                    (
                        it,
                        dict(
                            {
                                k: v
                                for k, v in a.items()
                                if k not in ("location", "position")
                            },
                            _k=id(a),
                        ),
                        where,
                    )
                )
                report["counts"]["socketed"] += len(it.children)
                continue
            used_slots.add(slot)
            it.set_position(MODE_EQUIPPED, slot, slot, 0, 0)
            items.append(it)
            report["counts"]["equipped"] += 1
        else:
            stored.append((it, a, where))
        report["counts"]["socketed"] += len(it.children)
    # inventory: the armory's own cells first, then anything that does not fit them anywhere free
    later = []
    for it, a, where in stored:
        pos = a.get("position") if isinstance(a.get("position"), dict) else {}
        x, y = pos.get("column"), pos.get("row")
        d = t.item(it.code)
        w_, h_ = (d.width, d.height) if d else (1, 1)
        cells = (
            {(x + dx, y + dy) for dx in range(w_) for dy in range(h_)}
            if isinstance(x, int) and isinstance(y, int)
            else None
        )
        if (
            (a.get("location") or {}).get("storage_id") == INVENTORY
            and cells is not None
            and x >= 0
            and y >= 0
            and x + w_ <= grid_w
            and y + h_ <= grid_h
            and not cells & taken
        ):
            taken |= cells
            it.set_position(MODE_STORED, 0, x, y, PAGE_INVENTORY)
            items.append(it)
            report["counts"]["inventory"] += 1
        else:
            later.append((it, a, where, w_, h_))
    # the personal stash is empty in an import (the armory does not show it): room for what does not fit
    try:
        stash_w, stash_h = t.grid(PAGE_STASH, cid)
    except ValueError:
        stash_w = stash_h = 0
    pages = [
        (PAGE_INVENTORY, "inventory", grid_w, grid_h, taken),
        (PAGE_STASH, "stash", stash_w, stash_h, set()),
    ]

    def place(it: Item, a: dict, where: str) -> None:
        """Into the first free cells of the inventory, then of the stash; a gap only when both are full."""
        d = t.item(it.code)
        w_, h_ = (d.width, d.height) if d else (1, 1)
        for page, pname, gw, gh, used in pages:
            spot = next(
                (
                    (x, y)
                    for y in range(gh)
                    for x in range(gw)
                    if x + w_ <= gw
                    and y + h_ <= gh
                    and not {(x + dx, y + dy) for dx in range(w_) for dy in range(h_)}
                    & used
                ),
                None,
            )
            if spot is not None:
                break
        else:
            report["gaps"].append(
                {
                    "item": _label(a),
                    "where": where,
                    "reason": "no room left in the inventory or the stash",
                }
            )
            return
        used |= {(spot[0] + dx, spot[1] + dy) for dx in range(w_) for dy in range(h_)}
        it.set_position(MODE_STORED, 0, spot[0], spot[1], page)
        items.append(it)
        report["counts"]["inventory" if page == PAGE_INVENTORY else "stash"] += 1
        ctx.note(
            a,
            where,
            [
                f"placed at {pname} cell {spot[0]},{spot[1]} (its own place was "
                "not free or not in the inventory)"
            ],
        )

    for it, a, where, _w, _h in later:
        place(it, a, where)

    # mercenary
    merc_items: list[Item] = []
    merc = data.get("mercenary") if isinstance(data.get("mercenary"), dict) else None
    merc_ok = False
    raw_id = merc.get("id") if merc is not None else None
    no_merc = (
        raw_id is None
        or raw_id is False
        or (isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id == 0)
    )
    if merc and not no_merc:
        mtype, mname, mexp = (
            merc.get("type"),
            merc.get("name_id"),
            merc.get("experience"),
        )
        mseed = 0
        problem = None
        if not (isinstance(raw_id, int) and not isinstance(raw_id, bool)):
            problem = "its id, type, name or experience is missing"
        elif not all(
            isinstance(v, int) and not isinstance(v, bool) for v in (mtype, mname, mexp)
        ):
            problem = "its type, name or experience is missing"
        else:
            mseed = raw_id & 0xFFFFFFFF if -0x80000000 <= raw_id < 0 else raw_id
            if -0x80000000 <= mexp < 0:
                mexp &= 0xFFFFFFFF
            if (
                not 0 <= mseed <= 0xFFFFFFFF
                or not 0 <= mtype <= 0xFFFF
                or not 0 <= mname <= 0xFFFF
                or not 0 <= mexp <= 0xFFFFFFFF
            ):
                problem = "its values do not fit"
            elif t.hirelings and mtype not in mercmod.types(t):
                problem = f"mercenary type {mtype} is not in this build's Hireling.txt"
        if problem:
            report["notes"].append(f"The mercenary was left out: {problem}.")
        else:
            merc_ok = True
            mlevel = _merc_level(t, mtype, mexp)
            mctx = Ctx(t, rnd, mlevel, pt=pt_idx)
            mslots: set[int] = set()
            for a in merc.get("items") or []:
                where = "mercenary " + _where(a)
                try:
                    it = build(mctx, a, where)
                except Gap as e:
                    report["gaps"].append(
                        {
                            "item": _label(a) if isinstance(a, dict) else "item",
                            "where": where,
                            "reason": str(e),
                        }
                    )
                    continue
                slot = (a.get("location") or {}).get("equipment_id")
                if not isinstance(slot, int) or not 1 <= slot <= 12 or slot in mslots:
                    mctx.note(
                        a,
                        where,
                        [
                            "its mercenary slot is unknown or taken twice; put in the "
                            "character's inventory (or stash) instead"
                        ],
                    )
                    place(it, a, where)
                    report["counts"]["socketed"] += len(it.children)
                    continue
                mslots.add(slot)
                it.set_position(MODE_EQUIPPED, slot, slot, 0, 0)
                merc_items.append(it)
                report["counts"]["mercenary"] += 1
                report["counts"]["socketed"] += len(it.children)
            ctx.changed.extend(mctx.changed)
            ctx.pt_used.extend(mctx.pt_used)
            ctx.pt_stale.extend(mctx.pt_stale)
            mercmod.write_header(
                ch.prefix,
                flags=mercmod.MERC_DEAD if merc.get("is_dead") is True else 0,
                seed=mseed,
                name_index=mname,
                mid=mtype,
                exp=mexp,
            )
            desc = merc.get("description") or merc.get("name") or "mercenary"
            if not t.hirelings:
                report["notes"].append(
                    f"Mercenary ({desc}) copied as the armory gives it; this build's "
                    "Hireling.txt was not available to check its type."
                )
    ch.items = ItemList(
        b"JM", items
    )  # after the mercenary: its extra items may land in the grids
    if not merc_ok:
        mercmod.write_header(ch.prefix, flags=0, seed=0, name_index=0, mid=0, exp=0)
    tail = bytearray(b"JM\x00\x00")  # no corpses
    if ch.expansion:
        tail += b"jf"
        if merc_ok:
            tail += ItemList(b"JM", merc_items).to_bytes()
        tail += b"kf\x00"  # no golem
    tail += ch.pd_tail
    ch.after_items = bytes(tail)
    ch.merc_items = ItemList(b"JM", merc_items) if merc_ok else None
    if (
        ch.expansion
    ):  # where set_merc_items finds the list: after "JM" 0 corpses and "jf"
        ch.merc_span = (6, 6 + (len(ch.merc_items.to_bytes()) if merc_ok else 0))
    ch.corpses = ItemList(b"JM", [])
    if data.get("failed_items"):
        for f in data["failed_items"]:
            report["gaps"].append(
                {
                    "item": str((f or {}).get("name") or "item")
                    if isinstance(f, dict)
                    else "item",
                    "where": "armory",
                    "reason": "the armory itself could not read this item",
                }
            )
    report["changed"] = _one_line_each(ctx)
    report["counts"]["skipped"] = len(report["gaps"])
    if isinstance(pd2tools, dict):
        report["pd2tools"] = _pt_report(pd2tools, ctx)
        report["notes"].append(report["pd2tools"]["note"])
    return ch, report


def _one_line_each(ctx: Ctx) -> list[dict]:
    """The caveats, one line per item (D320.1), in the order the items first got one; each says
    where the item's data came from."""
    from_pt = {u["_k"] for u in ctx.pt_used}
    out: dict = {}
    for c in ctx.changed:
        k = c.get("_k", id(c))
        if k in out:
            out[k]["note"] += "; " + c["note"]
        else:
            out[k] = {
                "item": c["item"],
                "where": c["where"],
                "note": c["note"],
                "source": ARMORY_PT if k in from_pt else ARMORY,
            }
    return list(out.values())


def _pt_report(pd2tools: dict, ctx: Ctx) -> dict:
    """What pd2.tools gave, for the report: the items whose data came from it and a note line."""
    used = [{k: v for k, v in u.items() if k != "_k"} for u in ctx.pt_used]
    season, upd = pd2tools.get("season"), pd2tools.get("updated")
    when = ""
    if _isint(upd) and upd > 0:
        import datetime as _dt

        when = _dt.datetime.fromtimestamp(upd / 1000, _dt.timezone.utc).strftime(
            "%Y-%m-%d"
        )
    about = ", ".join(
        x
        for x in (
            f"season {season}" if _isint(season) else "",
            f"saved {when}" if when else "",
        )
        if x
    )
    copy = "pd2.tools' copy of the armory" + (f" ({about})" if about else "")
    if pd2tools.get("status") != "ok":
        note = f"pd2.tools: {pd2tools.get('message') or 'not used'}; every item is from the PD2 armory alone."
    elif used:
        took = sorted(
            {x for u in used for x in u["took"]},
            key=["rare name", "affixes", "poison"].index,
        )
        note = (
            f"{copy} gave the stored {', '.join(took)} of {len(used)} item(s): "
            + ", ".join(u["item"] for u in used)
            + "; every other item is from the PD2 armory alone."
        )
    else:
        note = (
            f"{copy} had nothing to add (no rare ids or stored poison that check out); every item is "
            "from the PD2 armory alone."
        )
    if ctx.pt_stale:
        note += f" {len(ctx.pt_stale)} item(s) changed since that copy and were taken from the armory only."
    return {
        "status": pd2tools.get("status"),
        "season": season if _isint(season) else None,
        "updated": when or None,
        "items": used,
        "stale": len(ctx.pt_stale),
        "note": note,
    }


def _seed(data: dict, extra: str) -> bytes:
    """Seed for the item GUIDs: the same armory character gives the same bytes (the preview's file is
    the one written), whether the bot host sent the full answer or its trimmed copy."""

    def items(lst):
        return [
            [
                i.get("base_code"),
                i.get("name"),
                i.get("item_level"),
                items(i.get("socketed") or []),
            ]
            for i in lst or []
            if isinstance(i, dict)
        ]

    merc = data.get("mercenary") if isinstance(data.get("mercenary"), dict) else {}
    view = [
        extra,
        data["character"].get("name"),
        data["character"].get("level"),
        items(data.get("items")),
        items(merc.get("items")),
    ]
    return hashlib.sha256(json.dumps(view, default=str).encode()).digest()


def _merc_level(t: Tables, mtype: int, exp: int) -> int | None:
    """The mercenary's level from its experience and Hireling.txt's Exp/Lvl (experience for level L =
    L*L*(L+1) * Exp/Lvl, as bug-free-eureka's rip2d2s.js writes it); None without the table."""
    info = mercmod.types(t).get(mtype)
    if not info or info["exp_per_lvl"] <= 0:
        return None
    return mercmod.level_for_exp(info, exp, mercmod.max_merc_level(t))


def _where(a) -> str:
    if not isinstance(a, dict):
        return "?"
    loc = a.get("location") if isinstance(a.get("location"), dict) else {}
    if loc.get("storage_id") == EQUIPPED and loc.get("zone") != "Stored":
        slot = loc.get("equipment_id")
        from .items import EQUIP_SLOTS

        return "equipped " + (
            EQUIP_SLOTS[slot]
            if isinstance(slot, int) and 0 <= slot < len(EQUIP_SLOTS)
            else str(slot)
        )
    if loc.get("storage_id") == INVENTORY:
        return "inventory"
    return str(loc.get("storage") or loc.get("zone") or "?").lower()
