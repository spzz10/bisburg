"""The quest rewards page (Forge #1113, D1113.1-D1113.3): every quest reward the character keeps, by difficulty.

Each amount is a value of the PD2 brain entry that reads the reward from the game's code (`values`, written into
brain_values.py by `python3 -m brain.values`, D658.1): a changed reading changes the page. The reward items' names
come from the tables (Misc.txt through the string tables). Nothing here is from a wiki.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from ..tables import Tables
from .brain_values import VALUES as _BRAIN

DIFFICULTIES = ("Normal", "Nightmare", "Hell")

# (key, act, quest, from whom, brain entry, value name, unit, the reward in words, how the game gives it)
POINTS = (
    ("den-of-evil", 1, "Den of Evil", "Akara", "den-of-evil-skill-point", "skill_points",
     "Akara gives it when you talk to her after clearing the Den of Evil."),
    ("radament", 2, "Radament's Lair", "Radament", "radament-book-of-skill", "skill_points",
     "Radament drops a Book of Skill for each player still owed one; reading it gives the point, in the difficulty "
     "it dropped in."),
    ("lam-esen", 3, "Lam Esen's Tome", "Alkor", "lam-esen-stat-points", "stat_points",
     "Alkor gives them for the tome, and to every other player in Act III who has not had them yet."),
    ("golden-bird", 3, "The Golden Bird", "Alkor", "golden-bird-potion-of-life", "life",
     "Alkor gives a Potion of Life; drinking it adds the life to your base life. A second potion, or one taken to "
     "another difficulty, does nothing."),
    ("izual", 4, "The Fallen Angel", "Tyrael", "izual-skill-points", "skill_points",
     "Tyrael gives them when you talk to him after killing Izual."),
    ("anya-resistance", 5, "Prison of Ice", "Malah", "anya-resistance-scroll-as-player-base-stats", "resistance",
     "Malah gives a Scroll of Resistance; reading it adds to fire, cold, lightning and poison resistance, once for "
     "each difficulty it was read in."),
)
UNITS = {"skill_points": ("skill points", "skill point"), "stat_points": ("stat points", "stat point"),
         "life": ("life", "life"), "resistance": ("% all resistances", "% all resistances")}
TOTALS = (("skill_points", "Skill points"), ("stat_points", "Stat points"), ("life", "Life"),
          ("resistance", "All resistances (%)"))

# The rewards that are a service of an NPC, not a number, and the item rewards PD2 changes (D1113.3): their words.
# Each is once per difficulty (the quest record of the game's difficulty, D1113.2).
SERVICES = (
    ("imbue", 1, "Tools of the Trade", "Charsi", ["charsi-imbue-makes-a-rare", "phase-blade-imbue-may-give-armageddon-blade"],
     "Imbue", None),
    ("respec", 1, "Den of Evil", "Akara", ["akara-respec-once-per-difficulty", "skill-reset-turns-off-selected-auras"],
     "Free respec", None),
    ("gidbinn", 3, "Blade of the Old Religion", "Ormus", ["gidbinn-ring-pd2-after-step"], "Rare ring, corrupted", None),
    ("socket", 5, "Siege on Harrogath", "Larzuk", ["larzuk-socket-quest-count-by-quality"], "Sockets",
     {"href": "/bases", "text": "Larzuk's sockets for each base, by item level, on its base page"}),
    ("hell-maps", 5, "Prison of Ice", "Malah", ["hell-rare-quest-reward-adds-three-maps"], "Three maps with the rare item",
     None),
    ("personalize", 5, "Betrayal of Harrogath", "Anya", ["anya-personalize-writes-the-name",
                                                         "set-and-rare-items-can-be-personalized"], "Personalize", None),
)


# The rows in the game's order: by act, then the quest log's order, a quest's rewards together.
ORDER = ("den-of-evil", "respec", "imbue", "radament", "lam-esen", "gidbinn", "golden-bird", "izual", "socket",
         "anya-resistance", "hell-maps", "personalize")


def _value(entry: str, name: str):
    return (_BRAIN.get(entry) or {}).get(name)


def _service_text(key: str) -> str:
    """What a service does, in words, with its numbers from its entry's values."""
    if key == "imbue":
        v = _BRAIN["charsi-imbue-makes-a-rare"]
        return (f"Charsi makes one low, normal or superior quality item you give her rare, at item level your "
                f"character level plus {v['ilvl_bonus']} (your level alone up to level "
                f"{v['ilvl_bonus_above_level']}). It must have no sockets and be a type that can be imbued. In PD2 a Phase Blade may "
                f"become a special two-handed unique.")
    if key == "respec":
        return ("Before the reset, PD2 turns off the aura of your selected left or right skill. "
                "Akara gives back every skill point and puts strength, dexterity, vitality and energy back to the "
                "class's start, as points to spend again. In Hell she also offers it to a character whose Den of "
                "Evil reward came without it.")
    if key == "gidbinn":
        return "PD2 corrupts Ormus's rare ring at once: it always comes with one of the ring corruption outcomes."
    if key == "socket":
        return ("Larzuk adds sockets to one item that has none: its most for a low, normal or superior item, 1 or 2 "
                "for magic, 1 for rare, set, unique and crafted.")
    if key == "hell-maps":
        return "In Hell only, PD2 gives three random maps of item level 99 before Malah's rare item."
    if key == "personalize":
        return ("Anya writes your character's name on one item. In PD2 a set or rare item may be personalized as "
                "well as a normal or magic one; a unique may not.")
    raise KeyError(key)


def page(t: Tables) -> dict:
    """The quest rewards: each with its amount in each difficulty and the brain entry it rests on, the running totals
    per difficulty and the services. Raises KeyError when an entry lacks its value (a test holds them)."""
    rewards = []
    n = len(DIFFICULTIES)
    for key, act, quest, who, entry, unit, how in POINTS:
        v = _BRAIN[entry]
        amount = v[unit]
        once = v.get("once", "difficulty")
        per = [amount] * n if once == "difficulty" else [amount] + [0] * (n - 1)
        rec = {"key": key, "act": act, "quest": quest, "from": who, "kind": unit, "amount": amount,
               "gives": (f"+{amount}{UNITS[unit][0]}" if unit == "resistance"
                         else f"+{amount} {UNITS[unit][amount == 1]}"),
               "unit": "%" if unit == "resistance" else UNITS[unit][amount == 1], "per": per, "once": once,
               "how": how, "entries": [entry]}
        d = t.item(v["item"]) if v.get("item") else None
        name = (t.strings.get(d.namestr) or t.strings.get(d.code)) if d else None   # the game's name, never Misc.txt's
        if name:                                                                    # comment column
            # a string of several lines is drawn bottom up: the name is its last line, above it the use text
            rec["item"] = {"code": v["item"], "name": name.split("\n")[-1].strip()}
        rewards.append(rec)
    for key, act, quest, who, entries, what, link in SERVICES:
        rec = {"key": key, "act": act, "quest": quest, "from": who, "kind": "service", "gives": what,
               "service": _service_text(key), "once": "hell" if key == "hell-maps" else "difficulty",
               "entries": list(entries)}
        if link:
            rec["link"] = dict(link)
        rewards.append(rec)
    rewards.sort(key=lambda r: ORDER.index(r["key"]))
    totals = []
    for unit, name in TOTALS:
        per = [sum(r["per"][i] for r in rewards if r["kind"] == unit) for i in range(n)]
        running = [sum(per[:i + 1]) for i in range(len(per))]
        totals.append({"kind": unit, "name": name, "per": per, "running": running})
    return {"difficulties": list(DIFFICULTIES), "rewards": rewards, "totals": totals}
