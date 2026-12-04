"""Boss fight pages (Forge card #855, D855.1): one page per endgame fight, from its fight card.

The fights are fights.fights(): the uber fights and every map and dungeon boss. A page is fights.fight_card in Hell
as the chat gets it (D468.1), laid out row by row for a web page instead of the chat's lines: each attack mode and
skill with its damage per hit, its types, the curses, the boss's own resistances and immunities (monsters.py's
reading of MonStats), and with a character's sheet what that character takes from each hit, from the card's own
fights.defenses / _taken_hit / _taken_all, never a second sum. No new arithmetic is done here, and no advice is
given: numbers only (owner, card #855: the upgrade advisor is not in scope).

What the card does not cover is said in the player's words (GAPS, D855.3); the card's own `not_covered` is
worded for the chat, with decision numbers. The AI notes come from the brain's public entries, on the web side
(webui/fightpages.py): the save host has no brain (D487.1).
"""

from __future__ import annotations

import re

from ..tables import Tables, shared_base
from . import fights as F
from .common import DIFFICULTIES, difficulty_index
from . import monstermods as MM
from . import monsters as mo
from .dropfinder import _unique_slugs, index as drop_index

DIFFICULTY = "hell"   # every page's difficulty but an act boss's, which may be any of DIFFICULTIES (D1489.1)
D = 2
GROUP_UBER, GROUP_MAP = "uber", "map"
# The groups of the index, in the order the page lists them (fights.MAP_TIERS' words).
GROUPS = (("act boss", "Act bosses"), ("uber", "Uber and event fights"), ("tier 1 map boss", "Tier 1 map bosses"),
          ("tier 2 map boss", "Tier 2 map bosses"), ("tier 3 map boss", "Tier 3 map bosses"),
          ("dungeon first boss", "Dungeon first bosses"), ("dungeon final boss", "Dungeon final bosses"),
          ("unique map boss", "Unique map bosses"))

# What a page's numbers leave out (D855.3): fights.NOT_COVERED and UBER_NOT_COVERED in the player's words.
GAPS = (
    "Map and boss modifiers are not in these numbers. In a map, Project Diablo 2's code puts the map's mods on "
    "every monster (an element added to every hit, part of the physical damage dealt as an element), and a "
    "boss's random mods (fire enchanted and the like) add their own.",
    "Each number is one hit as the game's code adds it up: a missile hits with the damage of the skill it "
    "names or with its own, never both, plus its share of the attack's damage. A ring of missiles (a nova) "
    "hits you once. Where the code of a skill was not read, its parts are listed apart, not added up.",
    "A number is what one hit does when it lands. The boss's chance to hit you, and how often it uses each "
    "attack, are not here.",
    "Not counted for a character: block, avoid and dodge, absorb, life and mana leech, curses on the "
    "character, and a mercenary's or a party's auras unless the character's sheet already has them.",
    "Hell only, at the boss's own level in the installed build's tables; the five act bosses also in Normal "
    "and Nightmare.",
)
# GAPS' last line on one page: its own difficulty (D1489.1).
DIFF_GAP = "{diff} only, at the boss's own level in the installed build's tables."
UBER_GAP = ("The level of the fight (uber_difficulty, from the item that opened it) is counted for the "
            "bosses' life, skill levels and absorbs. What it does to their AI (shorter waits, which skill comes, "
            "phases at more life left) is not counted, nor the cap on absorbs.")
CHARACTER_GAP = ("Your resistances are your sheet's in {diff}, with its penalty, capped at your maximum; the "
                 "uncapped value is what a curse that lowers resistances takes from.")


# A code address left in a card's words (fights.PD2_HOW: "... as stats (1036E570): ..."): the public page shows
# none (D855.2), as brain/entry.py's LEAK_RE keeps them off the Game rules page (pd2save has no brain/ on the save host).
_ADDR = r"(?:(?:D2[A-Za-z]+|Fog|ProjectDiablo)\+0x[0-9A-Fa-f]+|(?<![0-9A-Za-z+])(?:10|6F)[0-9A-F]{6}(?![0-9A-Za-z]))"
_ADDR_RE = re.compile(rf"\s*\({_ADDR}(?:\s*,\s*{_ADDR})*\)|{_ADDR}")


def plain(v):
    """`v` with every code address taken out of its words (a parenthesis of addresses goes whole)."""
    if isinstance(v, str):
        return _ADDR_RE.sub("", v)
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


def _cache(t: Tables) -> dict:
    t = shared_base(t)   # D983.1
    c = t.__dict__.get("_boss_pages")
    if c is None:
        c = t.__dict__["_boss_pages"] = {}
    return c


def _drop_slugs(t: Tables) -> dict:
    """MonStats Id (lower case) -> the drop finder's page slug of that monster (D854.3)."""
    out: dict = {}
    for e in drop_index(t)["sources"]:
        if e.get("kind") != "superunique" and e.get("id"):
            out.setdefault(str(e["id"]).lower(), e["slug"])
    return out


def _index(t: Tables) -> list:
    c = _cache(t)
    if "index" in c:
        return c["index"]
    drops = _drop_slugs(t)
    out = []
    for f in F.fights(t):
        uber = f["where"] not in F.MAP_TIERS.values() and not f.get("act")
        mons = []
        for mid in f["ids"]:
            r = F._row(t, mid)
            m = {"name": mo._mon_name(t, r), "id": mid}
            if drops.get(mid.lower()):
                m["drops"] = drops[mid.lower()]
            mons.append(m)
        e = {"name": f["name"], "key": f["key"], "where": place(f["where"]),
             "group": F.ACT_WHERE if f.get("act") else GROUP_UBER if uber else f["where"], "monsters": mons,
             "uber_scaled": F.uber_fight(t, f), "_f": f}
        out.append(e)
    _unique_slugs(out, lambda e: e["key"])
    c["index"] = out
    c["by_slug"] = {e["slug"]: e for e in out}
    return out


def place(where: str) -> str:
    """fights' `where` without its note on which module knows it: "Rathma's fight (drops.py: ...)" -> "Rathma's fight"."""
    w = re.sub(r"\s*\([^)]*\)", "", where).strip()
    return w[:1].upper() + w[1:]


def _public(e: dict) -> dict:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def index(t: Tables) -> dict:
    """Every fight with its page slug, group and monsters (each with its drop finder slug), tables only."""
    return {"fights": [_public(e) for e in _index(t)], "groups": [list(g) for g in GROUPS], "gaps": list(GAPS),
            "difficulty": DIFFICULTY}


def drop_links(t: Tables) -> dict:
    """The drop finder's monster slug -> the boss fight page slug of a fight that monster is in (D855.4)."""
    out: dict = {}
    for e in _index(t):
        for m in e["monsters"]:
            if m.get("drops"):
                out.setdefault(m["drops"], e["slug"])
    return out


def find(t: Tables, slug: str) -> dict | None:
    _index(t)
    return _cache(t)["by_slug"].get(str(slug or ""))


# ---- one page ---------------------------------------------------------------------------------

def _took(dfn: dict | None, fn) -> dict:
    if dfn is None:
        return {}
    took = fn()
    return {"taken": took, "taken_total": F.total(took)}


def _hit_row(x: dict, dfn: dict | None) -> dict:
    """One per-hit entry of a skill (fights._per_hit) with what the character takes (fights._taken_hit)."""
    row = {"damage": x["damage"], "total": F.total(x["damage"])}
    for k in ("poison_frames", "per_cast", "by", "damage_rate"):
        if x.get(k):
            row[k] = x[k]
    if x.get("hits"):
        row["hits"] = F.hits_text(x["hits"])
    if x.get("per_second"):
        row["per_second"] = x["per_second"]
    row.update(_took(dfn, lambda: F._taken_hit(dfn, x)))
    if dfn is not None and x.get("per_second"):
        row["taken_second"] = F._taken_hit(dfn, x, F.FRAMES_PER_SECOND)
    return row


def skill_label(t: Tables, key: str) -> str:
    """The game's own name for a monster skill the card names by its Skills.txt key (D878.1): Tables.skill_name,
    which reads the SkillDesc.txt row's `str name` string for a row on a skill tree ("LucionDash" -> "Charge",
    "ZharBarrage" -> "Ice Barrage"); and for a skill of no class whose own SkillDesc row is on no tree, that row's
    `str name` string too ("FingermageBossNova" -> "Bone Nova", D878.2). The key itself where the tables have no
    string (the UberDiab* skills and most of Lucion's have no SkillDesc row at all)."""
    sid = _skill_ids(t).get(key.strip().lower())
    if sid is None:
        return key
    name = t.skill_name(sid)
    if name.strip().lower() == key.strip().lower() and not t.skills[sid].get("charclass", "").strip():
        own = t.strings.get(t.skill_desc(sid).get("str name", "").strip(), "").strip()
        if own:
            return own
    return name


def _skill_ids(t: Tables) -> dict:
    k = "_bp_skill_ids"
    if k not in t._extra:
        t._extra[k] = {r.get("skill", "").strip().lower(): i for i, r in t.skills.items()
                       if r.get("skill", "").strip()}
    return t._extra[k]


def _rows(t: Tables, m: dict, dfn: dict | None) -> list:
    """The monster's attacks and skills, one row each, in the card's order (fights._lines). A skill row's `label`
    is the game's name for it (skill_label) and `key` its Skills.txt key."""
    rows = []
    for mode, a in m["attacks"].items():
        row = {"kind": "attack", "label": mode, "mode": mode, "effects": list(a.get("effects") or [])}
        if a["damage"]:
            row["damage"] = a["damage"]
            row["total"] = F.total(a["damage"])
            frames = (a.get("frames") or {}).get("poison", 0)
            if frames:
                row["poison_frames"] = frames
            row.update(_took(dfn, lambda: F._taken_all(dfn, a["damage"])))
        else:
            row["kind"] = "effect"
        rows.append(row)
    for s in m["skills"]:
        row = {"label": skill_label(t, s["skill"]), "key": s["skill"], "mode": s.get("mode", ""), "level": s["level"]}
        if "curse" in s:
            row.update(kind="curse", curse=s["curse"], lines=list(s.get("curse_lines") or []))
        elif "summons" in s:
            row.update(kind="summon", summons=s["summons"], summon_deals=list(s.get("summon_deals") or []))
        elif "per_hit" in s:
            h = s["per_hit"]
            row.update(kind="skill", **_hit_row(h, dfn))
            if h.get("also"):
                row["also"] = [_hit_row(x, dfn) for x in h["also"]]
        else:
            row.update(kind="apart", not_added=s.get("not_added") or "", sources=[
                {"from": src["from"], **({"damage": src["damage"], **_took(dfn, lambda: F._taken_all(dfn, src["damage"]))}
                                         if "damage" in src else {})}
                for src in s.get("sources") or []])
            if s.get("sources_total"):
                row["sources_total"] = s["sources_total"]
        rows.append(row)
    return rows


def _props(t: Tables, r: dict, d: int = D) -> list:
    """The boss's MonProp lines (monsters._props): the words, and the table's own code apart."""
    out = []
    for p in mo._props(t, r, d):
        words, _sep, raw = p.partition(" [")
        if p.startswith("["):
            words, raw = "", p[1:]
        out.append({"text": words.strip(), "raw": raw.rstrip("]").strip()})
    return out


def _character(sheet: dict, dfn: dict, card: dict, name: str | None) -> dict:
    vit = (sheet.get("vitals") or {}).get("life")
    life = vit.get("value") if isinstance(vit, dict) else vit
    res = {el: dict(dfn["resistances"][el], needed=el in card["resistances"] or el == "magic" and "magic" in card["deals"])
           for el in list(F.ELEMENTS) + ["magic"]}
    return {"name": name or sheet.get("name"), "life": life, "resistances": res,
            "damage_reduced_pct": dfn["damage_reduced_pct"], "damage_reduced": dfn["damage_reduced"],
            "magic_damage_reduced": dfn["magic_damage_reduced"], "damage_reduced_pct_cap": F.PHYS_DR_CAP,
            "hard_max_resist": F.HARD_MAX_RES}


def page(t: Tables, slug: str, uber_difficulty: int | None = None, sheet: dict | None = None,
         name: str | None = None, difficulty: str | None = None) -> dict:
    """The page of fight `slug`: its card in `difficulty` (None = Hell) laid out by monster and row; only the five
    act bosses have a Normal and a Nightmare page (D1489.1), every other fight is Hell's. ValueError for an unknown
    slug, a difficulty that is none or that the fight has no page in, or a bad uber_difficulty (fights.fight_card's
    own refusal)."""
    e = find(t, slug)
    if e is None:
        raise ValueError(f"no boss fight page {str(slug)[:60]!r}")
    D = difficulty_index(difficulty)
    D = 2 if D is None else D
    diff = DIFFICULTIES[D]
    if diff != DIFFICULTY and e["group"] != F.ACT_WHERE:
        raise ValueError(f"{e['name']} has a page in Hell only: only the act bosses have Normal and Nightmare pages")
    card = F.fight_card(t, e["_f"], diff, sheet, uber_difficulty)
    dfn = F.defenses(sheet, diff) if sheet else None
    mons = []
    from . import monsterpages as MO     # it imports this module
    pages = MO.slugs(t)
    for m, ref in zip(card["detail"], e["monsters"]):
        r = F._row(t, m["id"])
        res, imm = mo._resists(r, D)
        out = {"name": m["name"], "id": m["id"], "level": m["level"], "life": m["life"],
               "defense": mo._scaled(t, r, D, m["level"])["defense"], "resists": res, "immune": imm,
               "deals": list(m["deals"]), "props": _props(t, r, D), "rows": _rows(t, m, dfn)}
        if ref.get("drops"):
            out["drops"] = ref["drops"]
        if pages.get(str(m["id"]).lower()):
            out["page"] = pages[str(m["id"]).lower()]   # D1223.5: a monster type that spawns has its own page
        fixed = MM.fixed_mods(t, m["id"])
        if fixed:
            out["fixed_mods"] = fixed   # D1256.4: the uber's fixed modifiers, each linked on the modifiers page
        if "uber" in m:
            u = m["uber"]
            out["uber"] = {"life": u["life"], "life_rule": u["life_rule"], "skill_levels": u["skill_levels"],
                           "absorbs": {F.ABSORB_NAMES[k]: v for k, v in (u.get("stats") or {}).items()
                                       if k in F.ABSORB_NAMES and v},
                           "damage_reduced_pct": (u.get("stats") or {}).get("damageresist", 0),
                           "poison_length_reduced_pct": (u.get("stats") or {}).get("item_poisonlengthresist", 0),
                           "per_other_player": u.get("per_other_player") or {}}
        mons.append(out)
    pen = mo._resist_penalty(t).get(diff, 0)
    out = {**_public(e), "difficulty": diff, "deals": card["deals"], "resistances": card["resistances"],
           "not_counted": card["not_counted"], "resist_penalty": pen, "physical": "physical" in card["deals"],
           "magic": "magic" in card["deals"], "curses": [], "monsters": mons, "not_added": card.get("not_added") or [],
           "gaps": list(GAPS[:-1]) + [DIFF_GAP.format(diff=diff.capitalize())] + ([UBER_GAP] if e["uber_scaled"] else [])}
    for m in mons:
        for row in m["rows"]:
            if row["kind"] == "curse":
                out["curses"].append({"monster": m["name"], "skill": row["label"], "level": row["level"],
                                      "stats": row["curse"], "lines": row["lines"]})
    if e["uber_scaled"]:
        out["uber_difficulty"] = card.get("uber_difficulty", 0)
        out["uber_difficulty_max"] = F.drops.UBER_DIFFICULTY_MAX
    if dfn is not None:
        out["character"] = _character(sheet, dfn, card, name)
        out["gaps"].append(CHARACTER_GAP.format(diff=diff.capitalize()))
    return plain(out)
