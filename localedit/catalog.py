"""Names a player types -> what the save tool means (D-owner-2026-12-04-localedit.3).

The model copies the player's words ("shako", "enigma in an archon plate", "ber"); this module, not the model,
decides what they name. Every entry comes from the installed tables: uniques, set items and runewords as the
item forge lists them (`forge.options`, so the ids are the forge's own), plain items (runes, gems, potions,
keys, bases...) from the item table, skills from the character's class. `ALIASES` holds only the players' short
names for those (community words, not game facts): each one must name an entry the tables have, which a test
checks.

A match is an alias, then exact (after folding case, apostrophes and spaces), then the name's words or word
starts, then an owner with a kind of item ("trang armor": the Trang-Oul piece whose base is a body armour),
then a typo of a name. More than one equally good match is not guessed: `Match.choices` lists them and the app
asks the player. Nothing matched: `Match.near` holds the names that come closest, for the app to offer.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from pd2save import forge
from pd2save.tables import CLASS_CODES, Tables
from pd2save.tooltip import clean

# Players' short names -> the table's name. Lower case keys; values are names as the tables show them.
ALIASES: dict[str, str] = {
    # uniques
    "shako": "Harlequin Crest",
    "harlequin": "Harlequin Crest",
    "soj": "The Stone of Jordan",
    "facet": "Rainbow Facet",
    "leoric": "Arm of King Leoric",
    "leorics": "Arm of King Leoric",
    "string": "String of Ears",
    "soe": "String of Ears",
    "stone of jordan": "The Stone of Jordan",
    "bk": "Bul-Kathos' Wedding Band",
    "bk ring": "Bul-Kathos' Wedding Band",
    "bul kathos ring": "Bul-Kathos' Wedding Band",
    "mara": "Mara's Kaleidoscope",
    "maras": "Mara's Kaleidoscope",
    "griffs": "Griffon's Eye",
    "griffon": "Griffon's Eye",
    "arach": "Arachnid Mesh",
    "arachs": "Arachnid Mesh",
    "tgods": "Thundergod's Vigor",
    "thundergods": "Thundergod's Vigor",
    "wf": "Windforce",
    "titans": "Titan's Revenge",
    "tyraels": "Tyrael's Might",
    "wisp": "Wisp Projector",
    "nagel": "Nagelring",
    "raven": "Raven Frost",
    "ravenfrost": "Raven Frost",
    "dwarf": "Dwarf Star",
    "anni": "Annihilus",
    "torch": "Hellfire Torch",
    "gheeds": "Gheed's Fortune",
    "occy": "The Oculus",
    "oculus": "The Oculus",
    "wizzy": "Wizardspike",
    "skin": "Skin of the Vipermagi",
    "vmagi": "Skin of the Vipermagi",
    "viper": "Skin of the Vipermagi",
    "magefist": "Magefist",
    "frostburn": "Frostburn",
    "chancies": "Chance Guards",
    "chance guards": "Chance Guards",
    "goldwrap": "Goldwrap",
    "wartravs": "War Traveler",
    "war travs": "War Traveler",
    "travs": "War Traveler",
    "sandstorm": "Sandstorm Trek",
    "treks": "Sandstorm Trek",
    "waterwalks": "Waterwalk",
    "gores": "Gore Rider",
    "gore riders": "Gore Rider",
    "dracs": "Dracul's Grasp",
    "draculs": "Dracul's Grasp",
    "steelrends": "Steelrend",
    "verdungos": "Verdungo's Hearty Cord",
    "dungo": "Verdungo's Hearty Cord",
    "dungos": "Verdungo's Hearty Cord",
    "string of ears": "String of Ears",
    "vipermagi": "Skin of the Vipermagi",
    "shaftstop": "Shaftstop",
    "duriels": "Duriel's Shell",
    "andys": "Andariel's Visage",
    "andariels": "Andariel's Visage",
    "nightwings": "Nightwing's Veil",
    "kiras": "Kira's Guardian",
    "crown of ages": "Crown of Ages",
    "coa": "Crown of Ages",
    "jmod": "Jalal's Mane",
    "jalals": "Jalal's Mane",
    "hoz": "Herald of Zakarum",
    "stormshield": "Stormshield",
    "homunculus": "Homunculus",
    "ss": "Stormshield",
    "storm": "Stormshield",
    "fathom": "Death's Fathom",
    "eschutas": "Eschuta's Temper",
    "eschuta": "Eschuta's Temper",
    "deaths web": "Death's Web",
    "dweb": "Death's Web",
    "buriza": "Buriza-Do Kyanon",
    "eaglehorn": "Eaglehorn",
    "doombringer": "Doombringer",
    "grandfather": "The Grandfather",
    "gf": "The Grandfather",
    "reapers": "The Reaper's Toll",
    "highlords": "Highlord's Wrath",
    "highlord": "Highlord's Wrath",
    "metalgrid": "Metalgrid",
    "atmas": "Atma's Scarab",
    "cats eye": "The Cat's Eye",
    "tal ammy": "Tal Rasha's Adjudication",
    "tal amulet": "Tal Rasha's Adjudication",
    "tal belt": "Tal Rasha's Fine-Spun Cloth",
    "tal armor": "Tal Rasha's Guardianship",
    "tal armour": "Tal Rasha's Guardianship",
    "tal helm": "Tal Rasha's Horadric Crest",
    "tal orb": "Tal Rasha's Lidless Eye",
    # runewords
    "cta": "Call to Arms",
    "hoto": "Heart of the Oak",
    "coh": "Chains of Honor",
    "botd": "Breath of the Dying",
    "insight": "Insight",
    "infinity": "Infinity",
    "enigma": "Enigma",
    "spirit": "Spirit",
    "grief": "Grief",
    "fortitude": "Fortitude",
    "forti": "Fortitude",
    "fort": "Fortitude",
    "enig": "Enigma",
    "nigma": "Enigma",
    "infi": "Infinity",
    "last wish": "Last Wish",
    "doom": "Doom",
    "beast": "Beast",
    "faith": "Faith",
    "phoenix": "Phoenix",
    "dream": "Dream",
    "exile": "Exile",
    "fury": "Fury",
    "treachery": "Treachery",
    "smoke": "Smoke",
    "stealth": "Stealth",
    "lore": "Lore",
    "rhyme": "Rhyme",
    "white": "White",
    "memory": "Memory",
    "obedience": "Obedience",
    "pride": "Pride",
    "bramble": "Bramble",
    "dragon": "Dragon",
    "duress": "Duress",
    "edge": "Edge",
    "harmony": "Harmony",
    "ice": "Ice",
    "silence": "Silence",
    "wealth": "Wealth",
    "zephyr": "Zephyr",
    "kingslayer": "Kingslayer",
    "hand of justice": "Hand of Justice",
    "hoj": "Hand of Justice",
    "eternity": "Eternity",
    # plain items
    "gc": "Grand Charm",
    "lc": "Large Charm",
    "sc": "Small Charm",
    "pb": "Phase Blade",
    "gt": "Giant Thresher",
    "ap": "Archon Plate",
    "mp": "Mage Plate",
    "wss": "Worldstone Shard",
    "gface": "Guillaume's Face",
    "guillaumes": "Guillaume's Face",
    "cv": "Colossus Voulge",
    "cb": "Colossus Blade",
    "ca": "Cryptic Axe",
    "gpa": "Great Poleaxe",
    "ba": "Berserker Axe",
    "zerker": "Berserker Axe",
    "zerk": "Berserker Axe",
    "zerker axe": "Berserker Axe",
    "full rejuv": "Full Rejuvenation Potion",
    "rejuv": "Rejuvenation Potion",
    "token": "Token of Absolution",
    "tp scroll": "Scroll of Town Portal",
    "town portal scroll": "Scroll of Town Portal",
    "tp": "Scroll of Town Portal",
    "id scroll": "Scroll of Identify",
    "identify scroll": "Scroll of Identify",
    "tp tome": "Tome of Town Portal",
    "tp book": "Tome of Town Portal",
    "town portal tome": "Tome of Town Portal",
    "id tome": "Tome of Identify",
    "id book": "Tome of Identify",
    "identify tome": "Tome of Identify",
    "pskull": "Perfect Skull",
    "pruby": "Perfect Ruby",
    "ptopaz": "Perfect Topaz",
    "pamy": "Perfect Amethyst",
    "pamethyst": "Perfect Amethyst",
    "pdiamond": "Perfect Diamond",
    "psapphire": "Perfect Sapphire",
    "pemerald": "Perfect Emerald",
}
# What a word in the player's text means as a place ("my stash") is the resolver's; these are plain item kinds
# the catalog never offers as an answer (quest items, unused rows, the old pre-season copies).
_SKIP_NAME = re.compile(r"\(old\)|^not used$|^unused|^dummy", re.I)

# Players' words for a kind of item -> the game's item types (ItemTypes.txt codes; a type's children count, so
# "helm" is a circlet, a pelt and a barbarian helm too). "trang armor", "ik helm", "sigons shield": the word
# says which of an owner's or a set's items is meant, by its base in the tables. Community words, not game facts.
KIND_WORDS: dict[str, tuple[str, ...]] = {
    "armor": ("tors",),
    "armour": ("tors",),
    "chest": ("tors",),
    "chestpiece": ("tors",),
    "body": ("tors",),
    "torso": ("tors",),
    "plate": ("tors",),
    "helm": ("helm",),
    "helmet": ("helm",),
    "hat": ("helm",),
    "headpiece": ("helm",),
    "cap": ("helm",),
    "mask": ("helm",),
    "crown": ("helm",),
    "circlet": ("circ",),
    "diadem": ("circ",),
    "tiara": ("circ",),
    "gloves": ("glov",),
    "glove": ("glov",),
    "gauntlets": ("glov",),
    "gauntlet": ("glov",),
    "gaunts": ("glov",),
    "gaunt": ("glov",),
    "mitts": ("glov",),
    "mitt": ("glov",),
    "boots": ("boot",),
    "boot": ("boot",),
    "shoes": ("boot",),
    "shoe": ("boot",),
    "greaves": ("boot",),
    "greave": ("boot",),
    "belt": ("belt",),
    "sash": ("belt",),
    "girdle": ("belt",),
    "shield": ("shld",),
    "ring": ("ring",),
    "amulet": ("amul",),
    "ammy": ("amul",),
    "amu": ("amul",),
    "necklace": ("amul",),
    "weapon": ("weap",),
    "wep": ("weap",),
    "weap": ("weap",),
    "sword": ("swor",),
    "axe": ("axe",),
    "mace": ("mace", "club"),
    "hammer": ("hamm",),
    "maul": ("hamm",),
    "bow": ("bow",),
    "crossbow": ("xbow",),
    "xbow": ("xbow",),
    "staff": ("staf",),
    "wand": ("wand",),
    "scepter": ("scep",),
    "sceptre": ("scep",),
    "orb": ("orb",),
    "dagger": ("knif",),
    "knife": ("knif",),
    "spear": ("spea",),
    "polearm": ("pole",),
    "javelin": ("jave",),
    "jav": ("jave",),
    "javs": ("jave",),
    "claw": ("h2h",),
    "claws": ("h2h",),
    "charm": ("char",),
    "jewel": ("jewl",),
}
# Short words for the owner in an item's or a set's name, written out ("ik armor" = Immortal King's ...).
OWNER_WORDS: dict[str, tuple[str, ...]] = {
    "ik": ("immortal", "king"),
    "bk": ("bul", "kathos"),
    "ck": ("cow", "king"),
    "tals": ("tal", "rasha"),
    "trangs": ("trang", "oul"),
    "nats": ("natalya",),
    "mavs": ("mavina",),
    "gris": ("griswold",),
}


def _owner_words(w: str) -> tuple[str, ...]:
    """The words a short owner name stands for, also as a possessive ("ik", "iks" from "ik's"); else itself."""
    if w not in OWNER_WORDS and len(w) >= 3 and w.endswith("s"):
        return OWNER_WORDS.get(w[:-1], (w,))
    return OWNER_WORDS.get(w, (w,))


_SMALL = ("the", "of", "a", "an", "s")
# Several items players ask for under one word ("3 of each key", "a set of keys", "all the perfect gems").
# Lower case, singular; the names are the tables'. A set's pieces are not listed here: they come from the
# tables' own set names (`Catalog.pieces`).
GROUPS: dict[str, tuple[str, ...]] = {
    "key": ("Key of Terror", "Key of Hate", "Key of Destruction"),
    "uber key": ("Key of Terror", "Key of Hate", "Key of Destruction"),
    "pandemonium key": ("Key of Terror", "Key of Hate", "Key of Destruction"),
    "keys to uber": ("Key of Terror", "Key of Hate", "Key of Destruction"),
    "keyset": ("Key of Terror", "Key of Hate", "Key of Destruction"),
    "uber keyset": ("Key of Terror", "Key of Hate", "Key of Destruction"),
    "organ": ("Diablo's Horn", "Baal's Eye", "Mephisto's Brain"),
    "essence": (
        "Twisted Essence of Suffering",
        "Charged Essence of Hatred",
        "Burning Essence of Terror",
        "Festering Essence of Destruction",
    ),
    "perfect gem": (
        "Perfect Amethyst",
        "Perfect Diamond",
        "Perfect Emerald",
        "Perfect Ruby",
        "Perfect Sapphire",
        "Perfect Topaz",
        "Perfect Skull",
    ),
    "pgem": (
        "Perfect Amethyst",
        "Perfect Diamond",
        "Perfect Emerald",
        "Perfect Ruby",
        "Perfect Sapphire",
        "Perfect Topaz",
        "Perfect Skull",
    ),
}
# words that say "all of them" beside a group's or a set's name
WHOLE_WORDS = (
    "each",
    "every",
    "all",
    "full",
    "whole",
    "entire",
    "complete",
    "set",
    "sets",
    "kind",
)
# One word players write for one word of a name, where it is not that word's start.
_WORDS = {
    "amy": "amethyst",
    "amys": "amethyst",
    "emmy": "emerald",
    "emmys": "emerald",
    "saph": "sapphire",
    "saphs": "sapphire",
    "rejuvs": "rejuvenation",
    "pot": "potion",
    "pots": "potion",
}


# stands for a word of a table name in Catalog.outside_names: on no word list, too short to start a name
NAME_WORD = "zz"

_APOSTROPHES = re.compile("[\u2018\u2019\u02bc\u2032]")


def normalize_apostrophes(s: str) -> str:
    """The text with every typographic apostrophe (curly quotes, modifier letter, prime) as a plain '."""
    return _APOSTROPHES.sub("'", s)


def fold(s: str) -> str:
    """Lower case, apostrophes and hyphens dropped, every other run of non-letters one space."""
    s = normalize_apostrophes(clean(str(s or ""))).lower().replace("'", "")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _singular(s: str) -> str:
    """'ber runes' -> 'ber rune', 'perfect amethysts' -> 'perfect amethyst' (a plural is only ever a count)."""
    w = s.split()
    if w and len(w[-1]) > 4 and w[-1].endswith("ies"):  # rubies
        w[-1] = w[-1][:-3] + "y"
    elif w and len(w[-1]) > 4 and w[-1].endswith("zes"):  # topazes
        w[-1] = w[-1][:-2]
    elif w and len(w[-1]) > 3 and w[-1].endswith("s") and not w[-1].endswith("ss"):
        w[-1] = w[-1][:-1]
    return " ".join(w)


def _possessives(name: str) -> set[str]:
    """The words a table name writes as a possessive, folded: "Arreat's Face" -> {"arreats"},
    "Hsarus' Iron Heel" -> {"hsarus"}, "Bul-Kathos' Wedding Band" -> {"kathos"}."""
    out = set()
    for tok in normalize_apostrophes(clean(name)).split():
        if tok.lower().endswith(("'s", "'")) and fold(tok):
            out.add(fold(tok).split()[-1])
    return out


# Players' short names for skills, per class (the class's code in the skill table). Lower case keys; values
# are names from that class's own skill table. Checked after an exact name and before word starts, so "bo"
# is Battle Orders on a barbarian, and a nickname of another class's skill is told apart from a typo.
SKILL_ALIASES: dict[str, dict[str, str]] = {
    "ama": {
        "ms": "Multiple Shot",
        "ls": "Lightning Strike",
        "lf": "Lightning Fury",
        "fend": "Fend",
        "fa": "Freezing Arrow",
        "ia": "Ice Arrow",
        "ga": "Guided Arrow",
        "ca": "Cold Arrow",
        "ea": "Exploding Arrow",
        "valk": "Valkyrie",
        "cs": "Charged Strike",
        "pj": "Poison Javelin",
        "lb": "Lightning Bolt",
    },
    "sor": {
        "fo": "Frozen Orb",
        "fb": "Fire Ball",
        "ts": "Thunder Storm",
        "es": "Energy Shield",
        "tele": "Teleport",
        "cl": "Chain Lightning",
        "blizz": "Blizzard",
        "lm": "Lightning Mastery",
        "fm": "Fire Mastery",
        "cm": "Cold Mastery",
        "gs": "Glacial Spike",
        "sf": "Static Field",
        "fw": "Fire Wall",
        "cb": "Charged Bolt",
        "ib": "Ice Bolt",
    },
    "nec": {
        "ce": "Corpse Explosion",
        "bs": "Bone Spear",
        "amp": "Amplify Damage",
        "lr": "Lower Resist",
        "pn": "Poison Nova",
        "bp": "Bone Prison",
        "ig": "Iron Golem",
        "sm": "Skeleton Mastery",
        "skeles": "Raise Skeleton Warrior",
        "raise skeleton": "Raise Skeleton Warrior",
        "raise skeletons": "Raise Skeleton Warrior",
        "skeleton": "Raise Skeleton Warrior",
        "skellies": "Raise Skeleton Warrior",
        "skeletons": "Raise Skeleton Warrior",
        "mages": "Raise Skeletal Mage",
        "decrep": "Decrepify",
    },
    "pal": {
        "hammer": "Blessed Hammer",
        "hammers": "Blessed Hammer",
        "bh": "Blessed Hammer",
        "foh": "Fist of the Heavens",
        "fana": "Fanaticism",
        "hs": "Holy Shield",
        "hf": "Holy Freeze",
        "conc": "Concentration",
        "sanc": "Sanctuary",
        "medi": "Meditation",
        "hb": "Holy Bolt",
        "salv": "Salvation",
        "convic": "Conviction",
    },
    "bar": {
        "bo": "Battle Orders",
        "bc": "Battle Command",
        "ww": "Whirlwind",
        "zerk": "Berserk",
        "dt": "Double Throw",
        "nr": "Natural Resistance",
        "fi": "Find Item",
        "wc": "War Cry",
        "la": "Leap Attack",
    },
    "dru": {
        "arma": "Armageddon",
        "bear": "Werebear",
        "fr": "Feral Rage",
        "fc": "Fire Claws",
        "cyclone": "Cyclone Armor",
        "nado": "Tornado",
        "canes": "Hurricane",
    },
    "ass": {
        "wof": "Wake of Fire",
        "woi": "Wake of Inferno",
        "ls": "Lightning Sentry",
        "ds": "Death Sentry",
        "mb": "Mind Blast",
        "bf": "Blade Fury",
        "bos": "Burst of Speed",
        "cos": "Cloak of Shadows",
        "sm": "Shadow Master",
        "dt": "Dragon Talon",
        "ts": "Tiger Strike",
        "cbs": "Charged Bolt Sentry",
        "cls": "Chain Lightning Sentry",
        "ps": "Phoenix Strike",
        "boi": "Blades of Ice",
        "cot": "Claws of Thunder",
        "fof": "Fists of Fire",
    },
}


def skill_nicknames(name: str) -> list[str]:
    """Every class's nicknames for the skill `name` (any class: the caller may not know it)."""
    f = fold(name)
    return [
        k for nicks in SKILL_ALIASES.values() for k, v in nicks.items() if fold(v) == f
    ]


def _fit(x: str, w: str) -> int:
    """How well a word the player wrote names a word of a name: 3 the word itself, 2 the word but for a final
    s ("tyrael" for "tyraels", "nats" for "nat"), 1 its start ("amy" for "amethyst"), 0 not at all."""
    if x == w:
        return 3
    if w == x + "s" or x == w + "s":
        return 2
    if w.startswith(x) or (len(x) >= 5 and x.endswith("s") and w.startswith(x[:-1])):
        return 1
    return 0


def _fits(qs: list[str], nw: list[str]) -> int:
    """The weakest fit among the player's words in a name's words; 0 when one of them is not in the name."""
    worst = 3
    for x in qs:
        best = max((_fit(x, w) for w in nw), default=0)
        if not best:
            return 0
        worst = min(worst, best)
    return worst


def _alike(a: str, b: str) -> bool:
    """Two words a letter or two apart ("shaco", "shako"); words of up to three letters only when equal."""
    if a == b:
        return True
    return (
        min(len(a), len(b)) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.75
    )


def _typo(a: str, b: str) -> bool:
    """`a` is `b` misspelled: as many words, each alike."""
    aw, bw = a.split(), b.split()
    # a slip keeps a word's first letter ("shaco", "infinty"); "bulwark" is not a Tulwar misspelled
    return len(aw) == len(bw) and all(
        _alike(x, y) and x[:1] == y[:1] for x, y in zip(aw, bw)
    )


@dataclass(frozen=True)
class Entry:
    kind: str  # "unique" | "set" | "runeword" | "item"
    name: str  # the tables' name, cleaned
    id: int | None  # forge row id (unique, set, runeword); None for a plain item
    code: (
        str | None
    )  # item code: the base of a unique or set item, the plain item itself
    note: str = ""  # what tells two entries of the same name apart (their base)
    ids: tuple = ()  # a runeword: every row of that name (PD2 has one per kind of base, Spirit's sword and shield)
    group: str = ""  # a set item: its set's name ("Orphan's Call"), which players use for its pieces too

    def label(self) -> str:
        what = {"unique": "unique", "set": "set item", "runeword": "runeword"}.get(
            self.kind, "item"
        )
        return f"{self.name} ({what}{', ' + self.note if self.note else ''})"


@dataclass
class Match:
    entry: Entry | None = None
    choices: list[Entry] = field(
        default_factory=list
    )  # several equally good: ask the player
    how: str = ""  # exact | alias | words | kind | close | none
    near: list[Entry] = field(
        default_factory=list
    )  # nothing matched: the closest names, to offer

    @property
    def ok(self) -> bool:
        return self.entry is not None


class Catalog:
    """Every name the chat can resolve, built once per table set (about 1,100 entries)."""

    def __init__(self, t: Tables):
        self.t = t
        self.entries: list[Entry] = []
        self._forgeable = {c for c in t.items if forge.forgeable_base(t, c)}
        for kind in ("unique", "set"):
            for r in forge.options(t, kind, "", limit=500)["results"]:
                code = r.get("base")
                self.entries.append(
                    Entry(
                        kind,
                        clean(r["name"]),
                        r["id"],
                        code,
                        clean(t.item_name(code)),
                        group=clean(r.get("set") or ""),
                    )
                )
        rows: dict[str, list[int]] = {}
        self._runes: dict[str, list[str]] = {}
        for r in forge.options(t, "runeword", "", limit=500)["results"]:
            if not r.get("unavailable"):
                rows.setdefault(clean(r["name"]), []).append(r["id"])
                self._runes.setdefault(
                    clean(r["name"]), [clean(n) for n in r.get("rune_names") or []]
                )
        for name, ids in rows.items():
            self.entries.append(Entry("runeword", name, ids[0], None, "", tuple(ids)))
        for code, d in t.items.items():
            name = clean(t.item_name(code)).strip()
            # gold is a number, not an item to add; a name with a line of its own above it is a quest's reward
            # (Potion of Life, Book of Skill), which the quests give
            if (
                not name
                or _SKIP_NAME.search(name)
                or code.strip() == "gld"
                or "\n" in name
            ):
                continue
            self.entries.append(Entry("item", name, None, code, d.kind))
        self.by_name: dict[str, list[Entry]] = {}
        for e in self.entries:
            self.by_name.setdefault(fold(e.name), []).append(e)
        for f in [
            f for f in self.by_name if f.startswith("the ")
        ]:  # "reapers toll" = "The Reaper's Toll"
            self.by_name.setdefault(f[4:], self.by_name[f])
        self._names = list(self.by_name)
        self._joined: dict[str, str] = {}
        for n in self._names:
            self._joined.setdefault(n.replace(" ", ""), n)
        # "arreats" -> Arreat's Face: the entries a name's possessive word names, built once for find
        self._poss: dict[str, list[Entry]] = {}
        for e in self.entries:
            for w in _possessives(e.name):
                self._poss.setdefault(w, []).append(e)

        # first word -> the names of two words or more that start with it, longest first, for _spelled
        self._phrases: dict[str, list[tuple[tuple[str, ...], str]]] = {}
        for f, es in self.by_name.items():
            ws = f.split()
            ws = tuple(ws[1:] if ws and ws[0] in ("the", "a", "an") else ws)
            if len(ws) > 1:
                self._phrases.setdefault(ws[0], []).append((ws, es[0].name))
        for names in self._phrases.values():
            names.sort(key=lambda n: -len(n[0]))

    # ------------------------------------------------------------ names spelled in a text
    def _spelled(self, words: list[str]) -> list[tuple[int, int, str]]:
        """(start, end, table name) of every name of two words or more that stands in full in the folded
        `words`, in their order: the longest first, none over another, the last word also as a plural."""
        hits = []
        for i, w in enumerate(words):
            for ws, name in self._phrases.get(w, ()):
                got = words[i : i + len(ws)]
                if tuple(got[:-1]) == ws[:-1] and ws[-1] in (
                    got[-1],
                    _singular(got[-1]),
                ):
                    hits.append((i, i + len(ws), name))
        out: list[tuple[int, int, str]] = []
        taken: set[int] = set()
        for i, j, name in sorted(hits, key=lambda h: (h[0] - h[1], h[0])):
            if taken.isdisjoint(range(i, j)):
                taken.update(range(i, j))
                out.append((i, j, name))
        return sorted(out)

    def names_in(self, text: str) -> list[str]:
        """The table names of two words or more `text` spells in full ("2 minion skulls" -> Minion Skull)."""
        return [name for _, _, name in self._spelled(fold(text).split())]

    def outside_names(self, text: str, names: list[str] | None = None) -> str:
        """`text` with each word of a table name it spells in full (one of `names`, when given) replaced by
        NAME_WORD, so "minion" in "minion skull" is not read as the mercenary. The rest stays as written."""
        text = normalize_apostrophes(text)
        spots = [m for m in re.finditer(r"[A-Za-z0-9']+", text) if fold(m.group())]
        words = [fold(m.group()) for m in spots]
        if words != fold(text).split():  # colour codes and the like
            return text if text == fold(text) else self.outside_names(fold(text), names)
        for i, j, name in reversed(self._spelled(words)):
            if names is None or name in names:
                for m in reversed(spots[i:j]):
                    text = text[: m.start()] + NAME_WORD + text[m.end() :]
        return text

    # ------------------------------------------------------------ items
    def find(self, text: str, kinds: tuple[str, ...] | None = None) -> Match:
        """What `text` names, among `kinds` (all when None)."""
        q = fold(text)
        if not q:
            return Match(how="none")
        row = re.fullmatch(r"(.+?)\s*#(\d+)", str(text).strip())
        if (
            row
        ):  # a choice the app offered among entries of one name ("Rainbow Facet #393")
            hit = [
                e
                for e in self.by_name.get(fold(row.group(1)), [])
                if e.id == int(row.group(2))
                and e.kind != "item"
                and (kinds is None or e.kind in kinds)
            ]
            if len(hit) == 1:
                return Match(hit[0], [], "exact")

        def keep(es: list[Entry]) -> list[Entry]:
            return [e for e in es if kinds is None or e.kind in kinds]

        # A player's short name first: "shako" and "torch" are the uniques, not the plain Shako or the Torch.
        # a short name's plural too, however short ("pbs", "gcs")
        for cand in dict.fromkeys((q, _singular(q), q[:-1] if q.endswith("s") else q)):
            if cand in ALIASES:
                hit = keep(self.by_name.get(fold(ALIASES[cand]), []))
                if hit:
                    return self._pick(hit, "alias")
        for cand in dict.fromkeys((q, _singular(q))):
            hit = keep(self.by_name.get(cand, []))
            if hit:
                return self._pick(hit, "exact")
        hit = keep(
            self.by_name.get(self._joined.get(q.replace(" ", ""), ""), [])
        )  # "wind force", "phaseblade"
        if hit:
            return self._pick(hit, "exact")
        qs = [_WORDS.get(w, w) for w in _singular(q).split()]
        m = (
            self._by_words(qs, keep)
            or self._by_kind(qs, keep)
            or self._by_same(qs, keep)
            or self._by_typo(" ".join(qs), keep)
        )
        # "arreats", "templars": the player's own word may be a name's possessive, not a plural
        if q != _singular(q):
            typed = [_WORDS.get(w, w) for w in q.split()]
            own = [
                e
                for e in keep(self._poss.get(typed[-1], []))
                if all(w in fold(e.name).split() for w in typed)
            ]
            if own:
                if (
                    m
                    and m.ok
                    and m.how != "close"
                    and all(fold(m.entry.name) != fold(e.name) for e in own)
                ):
                    # both readings: the player picks
                    return self._pick(own + [m.entry], "words")
                return self._pick(own, "words")
        return m or Match(how="none", near=self.near(" ".join(qs), kinds))

    def _named(self, text: str, keep) -> list[Entry]:
        """The entries `text` is a short name or the whole name of."""
        for cand in dict.fromkeys((text, _singular(text))):
            for n in (fold(ALIASES[cand]) if cand in ALIASES else None, cand):
                hit = keep(self.by_name.get(n, [])) if n else []
                if hit:
                    return hit
        return []

    def _by_same(self, qs: list[str], keep) -> Match | None:
        """ "andys visage", "harlequin crest shako", "stormshield monarch": a name, short or whole, with words
        that say the same item again: words of its name, another name for it, the base it is made on."""
        for i in range(len(qs) - 1, 0, -1):
            for head, tail in ((qs[:i], qs[i:]), (qs[i:], qs[:i])):
                for e in self._named(" ".join(head), keep):
                    if e.kind == "item":
                        continue
                    nw = fold(e.name).split() + (
                        fold(clean(self.t.item_name(e.code))).split() if e.code else []
                    )
                    again = {fold(o.name) for o in self._named(" ".join(tail), keep)}
                    if (
                        all(any(_fit(x, w) >= 2 for w in nw) for x in tail)
                        or fold(e.name) in again
                    ):
                        return self._pick([e], "alias")
        return None

    def _by_words(self, qs: list[str], keep) -> Match | None:
        """ "ber" -> Ber Rune, "tyrael" -> Tyrael's Might, "full rejuv" -> Full Rejuvenation Potion: every word
        the player wrote is a word of the name, or starts one. The player's own words beat a mere start ("hel"
        is the Hel Rune, not the Helm). Among those, the one name with a single other word is meant ("tal" is
        the Tal Rune, "healing" the Healing Potion); otherwise names that fit alike are not guessed among
        ("trang": five set items, "perfect": seven gems)."""
        best, hits = 0, {}
        for n in self._names:
            nw = n.split()
            if len(qs) > len(nw):
                continue
            fit = _fits(qs, nw)
            es = keep(self.by_name[n]) if fit and fit >= best else []
            if not es:
                continue
            if fit > best:
                best, hits = fit, {}
            for e in es:
                hits[e] = min(hits.get(e, 99), len(nw) - len(qs))
        if not hits:
            return None
        lone = [e for e, extra in hits.items() if extra <= 1]
        if len({fold(e.name) for e in lone}) == 1:
            return self._pick(lone, "words")
        return self._pick(list(hits), "words")

    def runes_of(self, e: Entry) -> list[str]:
        """The runes of a runeword, in its order, by their names in the tables."""
        return list(self._runes.get(e.name, []))

    def pieces(self, text: str) -> list[Entry]:
        """The items one name stands for when the player asks for all of them: a set's pieces ("tal rasha
        set", "ik set", "sigons"), by the set's name or its owner in the tables, or a group of plain items
        ("keys"). Empty when `text` names no one set or group."""
        qs = [
            w
            for w in _singular(fold(text)).split()
            if w not in WHOLE_WORDS and w not in _SMALL and not w.isdigit()
        ]
        if not qs:
            return []
        g = self.group(text)
        if g is not None:
            return g
        rest = [x for w in qs for x in _owner_words(w)]
        groups: dict[str, list[Entry]] = {}
        for e in self.entries:
            if e.kind == "set" and e.group:
                groups.setdefault(e.group, []).append(e)
        best, sets = 0, []
        for (
            g,
            es,
        ) in (
            groups.items()
        ):  # the set's own name, or the owner every piece is named after
            fit = max(
                _fits(rest, fold(g).split()),
                min(_fits(rest, fold(e.name).split()) for e in es),
            )
            if fit > best:
                best, sets = fit, []
            if fit and fit == best:
                sets.append(g)
        return groups[sets[0]] if len(sets) == 1 else []

    def group(self, text: str) -> list[Entry] | None:
        """The plain items a group's name stands for ("keys", "organs", "perfect gems", "runes"); None when
        `text` is no group's name."""
        q = " ".join(
            w
            for w in _singular(fold(text)).split()
            if w not in WHOLE_WORDS and w not in _SMALL and not w.isdigit()
        )
        for cand in dict.fromkeys((q, _singular(q))):
            if cand in GROUPS:
                out = [
                    self.by_name[fold(n)][0]
                    for n in GROUPS[cand]
                    if fold(n) in self.by_name
                ]
                return out if len(out) == len(GROUPS[cand]) else []
            if cand == "rune":  # "one of each rune": the tables' runes, El to Zod
                return sorted(
                    (
                        e
                        for e in self.entries
                        if e.kind == "item"
                        and e.code
                        and self.t.is_type(e.code, "rune")
                        and re.fullmatch(r"r\d\d", e.code)
                    ),
                    key=lambda e: e.code,
                )
        return None

    def kinds_in(self, text: str) -> list[tuple[str, ...]]:
        """The kinds of item `text` names ("spirit shield" -> the shield types), as item type codes."""
        return [KIND_WORDS[w] for w in _singular(fold(text)).split() if w in KIND_WORDS]

    def is_kind(self, code: str, said: list[tuple[str, ...]]) -> bool:
        return all(any(self.t.is_type(code, ty) for ty in types) for types in said)

    def _of_kind(self, e: Entry, said: list[tuple[str, ...]]) -> bool:
        return e.code is not None and all(
            any(self.t.is_type(e.code, ty) for ty in types) for types in said
        )

    def _by_kind(self, qs: list[str], keep) -> Match | None:
        """ "trang armor", "ik helm", "sigons shield", "soj ring": a word for a kind of item chooses among the
        unique and set items the other words name, by the item's own name, its set's name or a short name. The
        kind is read from the item's base in the tables."""
        said = [KIND_WORDS[w] for w in qs if w in KIND_WORDS]
        rest = [w for w in qs if w not in KIND_WORDS and w not in _SMALL]
        if not said or not rest:
            return None
        short = " ".join(rest)
        # "bk's ring": a short name's possessive too, however short
        bare = short[:-1] if short.endswith("s") else short
        for cand in dict.fromkeys((short, _singular(short), bare)):
            if (
                cand in ALIASES
            ):  # "shako helm", "enigma armor": a short name with its kind said again
                hit = [
                    e
                    for e in keep(self.by_name.get(fold(ALIASES[cand]), []))
                    if e.kind == "runeword" or self._of_kind(e, said)
                ]
                if hit:
                    return self._pick(hit, "alias")
        rest = [x for w in rest for x in _owner_words(w)]
        best, hits = 0, []
        for e in keep(self.entries):
            if e.kind not in ("unique", "set") or not self._of_kind(e, said):
                continue
            fit = max(
                _fits(rest, fold(e.name).split()),
                _fits(rest, fold(e.group).split()) if e.group else 0,
            )
            if fit > best:
                best, hits = fit, []
            if fit and fit == best:
                hits.append(e)
        return self._pick(hits, "kind") if hits else None

    def _by_typo(self, q: str, keep) -> Match | None:
        """A misspelling of a short name ("shaco") or of a table name ("infinty"): the same words, each a
        letter or two off. A name that merely looks alike is not taken ("trang armor" is not "tal armor")."""
        for n in difflib.get_close_matches(
            q, list(ALIASES) + self._names, n=5, cutoff=0.75
        ):
            if not _typo(q, n):
                continue
            hit = keep(self.by_name.get(fold(ALIASES[n]) if n in ALIASES else n, []))
            if hit:
                return self._pick(hit, "close")
        return None

    def near(
        self, text: str, kinds: tuple[str, ...] | None = None, n: int = 6
    ) -> list[Entry]:
        """The entries a name that matched nothing comes closest to: those that share the most of its words
        (an owner, a kind of item), else close spellings. For the app to offer, never to choose."""
        q = _singular(fold(text))
        qs = [w for w in q.split() if w not in _SMALL]
        said = [KIND_WORDS[w] for w in qs if w in KIND_WORDS]
        rest = [x for w in qs if w not in KIND_WORDS for x in _owner_words(w)]
        scored = []
        for e in self.entries:
            if kinds is not None and e.kind not in kinds:
                continue
            nw = fold(e.name).split() + fold(e.group).split()
            got = sum(
                1
                for x in rest
                if len(x) >= 3 and any(_fit(x, w) or _alike(x, w) for w in nw)
            )
            if got:
                score = got + (1 if said and self._of_kind(e, said) else 0)
                scored.append(
                    (score, difflib.SequenceMatcher(None, q, fold(e.name)).ratio(), e)
                )
        out: list[Entry] = []
        if scored:
            top = max(s[0] for s in scored)
            for _, _, e in sorted(
                (s for s in scored if s[0] == top), key=lambda s: -s[1]
            ):
                if all((o.name, o.kind) != (e.name, e.kind) for o in out):
                    out.append(e)
        else:
            for name in difflib.get_close_matches(
                q, list(ALIASES) + self._names, n=n, cutoff=0.7
            ):
                for e in self.by_name.get(
                    fold(ALIASES[name]) if name in ALIASES else name, []
                ):
                    if (kinds is None or e.kind in kinds) and all(
                        (o.name, o.kind) != (e.name, e.kind) for o in out
                    ):
                        out.append(e)
        special = [
            e for e in out if e.kind != "item"
        ]  # a unique and its plain base of one name: the unique
        out = [
            e
            for e in out
            if e.kind != "item" or all(fold(o.name) != fold(e.name) for o in special)
        ]
        return out[:n]

    def _pick(self, es: list[Entry], how: str) -> Match:
        """One entry, or the several the player must choose among. Entries of one name count once: a unique
        and a plain base of the same name is the unique (a short name already took "shako"), and two plain
        items of one name (PD2 keeps a second Phase Blade row) the one the forge makes, then the first."""
        by: dict[str, list[Entry]] = {}
        for e in es:
            by.setdefault(fold(e.name), []).append(e)
        out: list[Entry] = []
        for group in by.values():
            special = [e for e in group if e.kind != "item"]
            out += (
                special
                or ([e for e in group if e.code in self._forgeable] or group)[:1]
            )
        if len(out) == 1:
            return Match(out[0], [], how)
        return Match(None, out, how)

    def base(self, text: str, runeword: Entry | None = None) -> Match:
        """A base item (a plain weapon or armour) a runeword or an item is made on."""
        m = self.find(text, ("item",))
        if m.ok and self.t.items[m.entry.code].kind not in ("weapon", "armor"):
            return Match(how="none")
        m.near = [e for e in m.near if self.t.items[e.code].kind in ("weapon", "armor")]
        return m

    # ------------------------------------------------------------ skills
    def skill(
        self, text: str, class_id: int
    ) -> tuple[int, str] | list[tuple[int, str]] | None:
        """A skill on the class's tree: (id, name); several equally good: the list; none: None."""
        skills = [(sid, clean(n)) for sid, n in self.t.tree_skills(class_id)]
        q = fold(text)
        exact = [s for s in skills if fold(s[1]) == q]
        if exact:
            return exact[0]
        nicks = SKILL_ALIASES.get(CLASS_CODES[class_id], {})
        nick = nicks.get(q) or (
            nicks.get(q[:-1]) if q.endswith("s") else None
        )  # "fohs"
        if nick:
            hit = [s for s in skills if fold(s[1]) == fold(nick)]
            if hit:
                return hit[0]
        elif len(q) <= 3 and any(q in nicks for nicks in SKILL_ALIASES.values()):
            # another class's short name ("bo" asked of a paladin): not a guess at "Holy Bolt"
            return None
        qs = q.split()
        words = [
            s
            for s in skills
            if all(any(w.startswith(x) for w in fold(s[1]).split()) for x in qs)
        ]
        if len(words) == 1:
            return words[0]
        if words:
            return words
        names = {fold(n): (sid, n) for sid, n in skills}
        close = difflib.get_close_matches(q, list(names), n=1, cutoff=0.75)
        return names[close[0]] if close else None

    def skill_elsewhere(self, text: str, class_id: int) -> tuple[int, str] | None:
        """(class id, skill name) when `text` is another class's nickname for one skill ("foh" asked of a
        sorceress) and that skill is in the tables."""
        q = fold(text)
        hits = set()
        for cid, code in enumerate(CLASS_CODES):
            name = SKILL_ALIASES.get(code, {}).get(q)
            if (
                cid != class_id
                and name
                and any(fold(n) == fold(name) for _, n in self.t.class_skills(cid))
            ):
                hits.add((cid, name))
        return hits.pop() if len(hits) == 1 else None


# Players' words for a class ("my sorc", "the hammerdin"): a character is found by its class when it is the only
# one of that class in the Save folder.
CLASS_WORDS = {
    "Amazon": ("amazon", "zon", "ama", "javazon", "bowazon"),
    "Sorceress": ("sorceress", "sorc", "sorcy", "sorcerer", "sorceror"),
    "Necromancer": ("necromancer", "necro", "nec", "summoner", "summon necro"),
    "Paladin": (
        "paladin",
        "pally",
        "pal",
        "pala",
        "hammerdin",
        "hdin",
        "zealer",
        "smiter",
    ),
    "Barbarian": ("barbarian", "barb", "ww barb", "whirlwind barb"),
    "Druid": ("druid", "dru", "wind druid", "windy", "werewolf"),
    "Assassin": ("assassin", "sin", "trapsin", "mosaic"),
}


def character(text: str | None, chars: list[dict]) -> str | list[str] | None:
    """The character `text` names among the Save folder's ({name, class} each): exact, then a start, then the
    only one of a class ("my sorc"), then a close spelling. Several: the list."""
    if not text:
        return None
    names = [c["name"] for c in chars]
    q = fold(text)
    for w in ("my ", "the ", "our "):
        q = q[len(w) :] if q.startswith(w) else q
    by = {fold(n): n for n in names}
    if q in by:
        return by[q]
    starts = [n for f, n in by.items() if f.startswith(q) or q.startswith(f)]
    if len(starts) == 1:
        return starts[0]
    if starts:
        return starts
    inside = [n for f, n in by.items() if q in f]
    if len(inside) == 1:
        return inside[0]
    for cls, words in CLASS_WORDS.items():
        if q in words:
            of = [c["name"] for c in chars if c.get("class") == cls]
            return of[0] if len(of) == 1 else (of or None)
    close = difflib.get_close_matches(q, list(by), n=1, cutoff=0.7)
    return by[close[0]] if close else None
