"""Names a player types -> what the save tool means (D-owner-2026-12-04-localedit.3).

The model copies the player's words ("shako", "enigma in an archon plate", "ber"); this module, not the model,
decides what they name. Every entry comes from the installed tables: uniques, set items and runewords as the
item forge lists them (`forge.options`, so the ids are the forge's own), plain items (runes, gems, potions,
keys, bases...) from the item table, skills from the character's class. `ALIASES` holds only the players' short
names for those (community words, not game facts): each one must name an entry the tables have, which a test
checks.

A match is exact (after folding case, apostrophes and spaces), then an alias, then the name's word starts,
then a close spelling (difflib). More than one equally good match is not guessed: `Match.choices` lists them
and the app asks the player.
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
    "shako": "Harlequin Crest", "harlequin": "Harlequin Crest", "soj": "The Stone of Jordan",
    "stone of jordan": "The Stone of Jordan", "bk": "Bul-Kathos' Wedding Band", "bk ring": "Bul-Kathos' Wedding Band",
    "bul kathos ring": "Bul-Kathos' Wedding Band", "mara": "Mara's Kaleidoscope", "maras": "Mara's Kaleidoscope",
    "griffs": "Griffon's Eye", "griffon": "Griffon's Eye", "arach": "Arachnid Mesh", "arachs": "Arachnid Mesh",
    "tgods": "Thundergod's Vigor", "thundergods": "Thundergod's Vigor", "wf": "Windforce",
    "titans": "Titan's Revenge", "tyraels": "Tyrael's Might", "wisp": "Wisp Projector", "nagel": "Nagelring",
    "raven": "Raven Frost", "ravenfrost": "Raven Frost", "dwarf": "Dwarf Star", "anni": "Annihilus",
    "torch": "Hellfire Torch", "gheeds": "Gheed's Fortune", "occy": "The Oculus", "oculus": "The Oculus",
    "wizzy": "The Spirit Shroud", "skin": "Skin of the Vipermagi", "vmagi": "Skin of the Vipermagi",
    "viper": "Skin of the Vipermagi", "magefist": "Magefist", "frostburn": "Frostburn",
    "chancies": "Chance Guards", "chance guards": "Chance Guards", "goldwrap": "Goldwrap",
    "wartravs": "War Traveler", "war travs": "War Traveler", "travs": "War Traveler", "sandstorm": "Sandstorm Trek",
    "treks": "Sandstorm Trek", "waterwalks": "Waterwalk", "gores": "Gore Rider", "gore riders": "Gore Rider",
    "dracs": "Dracul's Grasp", "draculs": "Dracul's Grasp", "steelrends": "Steelrend", "verdungos": "Verdungo's Hearty Cord",
    "dungo": "Verdungo's Hearty Cord", "dungos": "Verdungo's Hearty Cord", "string of ears": "String of Ears",
    "soe": "String of Ears", "vipermagi": "Skin of the Vipermagi", "shaftstop": "Shaftstop",
    "duriels": "Duriel's Shell", "andys": "Andariel's Visage", "andariels": "Andariel's Visage",
    "nightwings": "Nightwing's Veil", "kiras": "Kira's Guardian", "crown of ages": "Crown of Ages", "coa": "Crown of Ages",
    "jmod": "Jalal's Mane", "jalals": "Jalal's Mane", "hoz": "Herald of Zakarum", "stormshield": "Stormshield",
    "homunculus": "Homunculus", "eschutas": "Eschuta's Temper", "eschuta": "Eschuta's Temper",
    "deaths web": "Death's Web", "dweb": "Death's Web", "buriza": "Buriza-Do Kyanon", "eaglehorn": "Eaglehorn",
    "doombringer": "Doombringer", "grandfather": "The Grandfather", "gf": "The Grandfather",
    "reapers": "The Reaper's Toll", "highlords": "Highlord's Wrath",
    "highlord": "Highlord's Wrath", "metalgrid": "Metalgrid", "atmas": "Atma's Scarab", "cats eye": "The Cat's Eye",
    "tal ammy": "Tal Rasha's Adjudication",
    "tal amulet": "Tal Rasha's Adjudication", "tal belt": "Tal Rasha's Fine-Spun Cloth",
    "tal armor": "Tal Rasha's Guardianship", "tal armour": "Tal Rasha's Guardianship",
    "tal helm": "Tal Rasha's Horadric Crest", "tal orb": "Tal Rasha's Lidless Eye",
    # runewords
    "cta": "Call to Arms", "hoto": "Heart of the Oak", "coh": "Chains of Honor", "botd": "Breath of the Dying",
    "insight": "Insight", "infinity": "Infinity", "enigma": "Enigma", "spirit": "Spirit", "grief": "Grief",
    "fortitude": "Fortitude", "forti": "Fortitude", "last wish": "Last Wish", "doom": "Doom", "beast": "Beast",
    "faith": "Faith", "phoenix": "Phoenix", "dream": "Dream", "exile": "Exile", "fury": "Fury",
    "treachery": "Treachery", "smoke": "Smoke", "stealth": "Stealth", "lore": "Lore", "rhyme": "Rhyme",
    "white": "White", "memory": "Memory", "obedience": "Obedience", "pride": "Pride", "bramble": "Bramble",
    "dragon": "Dragon", "duress": "Duress", "edge": "Edge", "harmony": "Harmony", "ice": "Ice",
    "silence": "Silence", "wealth": "Wealth", "zephyr": "Zephyr", "kingslayer": "Kingslayer",
    "hand of justice": "Hand of Justice", "hoj": "Hand of Justice", "eternity": "Eternity",
}
# What a word in the player's text means as a place ("my stash") is the resolver's; these are plain item kinds
# the catalog never offers as an answer (quest items, unused rows, the old pre-season copies).
_SKIP_NAME = re.compile(r"\(old\)|^not used$|^unused|^dummy", re.I)


def fold(s: str) -> str:
    """Lower case, apostrophes and hyphens dropped, every other run of non-letters one space."""
    s = clean(str(s or "")).lower().replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _singular(s: str) -> str:
    """'ber runes' -> 'ber rune', 'perfect amethysts' -> 'perfect amethyst' (a plural is only ever a count)."""
    w = s.split()
    if w and len(w[-1]) > 3 and w[-1].endswith("s") and not w[-1].endswith("ss"):
        w[-1] = w[-1][:-1]
    return " ".join(w)


# Players' short names for skills, per class (the class's code in the skill table). Lower case keys; values
# are names from that class's own skill table. Checked after an exact name and before word starts, so "bo"
# is Battle Orders on a barbarian, and a nickname of another class's skill is told apart from a typo.
SKILL_ALIASES: dict[str, dict[str, str]] = {
    "ama": {"ms": "Multiple Shot", "ls": "Lightning Strike", "lf": "Lightning Fury", "fend": "Fend",
            "fa": "Freezing Arrow", "ia": "Ice Arrow", "ga": "Guided Arrow", "ca": "Cold Arrow",
            "ea": "Exploding Arrow", "valk": "Valkyrie", "cs": "Charged Strike", "pj": "Poison Javelin",
            "lb": "Lightning Bolt"},
    "sor": {"fo": "Frozen Orb", "fb": "Fire Ball", "ts": "Thunder Storm", "es": "Energy Shield", "tele": "Teleport",
            "cl": "Chain Lightning", "blizz": "Blizzard", "lm": "Lightning Mastery", "fm": "Fire Mastery",
            "cm": "Cold Mastery", "gs": "Glacial Spike", "sf": "Static Field", "fw": "Fire Wall",
            "cb": "Charged Bolt", "ib": "Ice Bolt"},
    "nec": {"ce": "Corpse Explosion", "bs": "Bone Spear", "amp": "Amplify Damage", "lr": "Lower Resist",
            "pn": "Poison Nova", "bp": "Bone Prison", "ig": "Iron Golem", "sm": "Skeleton Mastery",
            "skeles": "Raise Skeleton Warrior", "skellies": "Raise Skeleton Warrior",
            "skeletons": "Raise Skeleton Warrior", "mages": "Raise Skeletal Mage", "decrep": "Decrepify"},
    "pal": {"hammer": "Blessed Hammer", "hammers": "Blessed Hammer", "bh": "Blessed Hammer",
            "foh": "Fist of the Heavens", "fana": "Fanaticism", "hs": "Holy Shield", "hf": "Holy Freeze",
            "conc": "Concentration", "sanc": "Sanctuary", "medi": "Meditation", "hb": "Holy Bolt",
            "salv": "Salvation", "convic": "Conviction"},
    "bar": {"bo": "Battle Orders", "bc": "Battle Command", "ww": "Whirlwind", "zerk": "Berserk",
            "dt": "Double Throw", "nr": "Natural Resistance", "fi": "Find Item", "wc": "War Cry",
            "la": "Leap Attack"},
    "dru": {"arma": "Armageddon", "bear": "Werebear", "fr": "Feral Rage", "fc": "Fire Claws",
            "cyclone": "Cyclone Armor", "nado": "Tornado", "canes": "Hurricane"},
    "ass": {"wof": "Wake of Fire", "woi": "Wake of Inferno", "ls": "Lightning Sentry", "ds": "Death Sentry",
            "mb": "Mind Blast", "bf": "Blade Fury", "bos": "Burst of Speed", "cos": "Cloak of Shadows",
            "sm": "Shadow Master", "dt": "Dragon Talon", "ts": "Tiger Strike", "cbs": "Charged Bolt Sentry",
            "cls": "Chain Lightning Sentry", "ps": "Phoenix Strike", "boi": "Blades of Ice",
            "cot": "Claws of Thunder", "fof": "Fists of Fire"},
}


def skill_nicknames(name: str) -> list[str]:
    """Every class's nicknames for the skill `name` (any class: the caller may not know it)."""
    f = fold(name)
    return [k for nicks in SKILL_ALIASES.values() for k, v in nicks.items() if fold(v) == f]


@dataclass(frozen=True)
class Entry:
    kind: str          # "unique" | "set" | "runeword" | "item"
    name: str          # the tables' name, cleaned
    id: int | None     # forge row id (unique, set, runeword); None for a plain item
    code: str | None   # item code: the base of a unique or set item, the plain item itself
    note: str = ""     # what tells two entries of the same name apart (their base)
    ids: tuple = ()    # a runeword: every row of that name (PD2 has one per kind of base, Spirit's sword and shield)

    def label(self) -> str:
        what = {"unique": "unique", "set": "set item", "runeword": "runeword"}.get(self.kind, "item")
        return f"{self.name} ({what}{', ' + self.note if self.note else ''})"


@dataclass
class Match:
    entry: Entry | None = None
    choices: list[Entry] = field(default_factory=list)   # several equally good: ask the player
    how: str = ""                                        # exact | alias | words | close | none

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
                self.entries.append(Entry(kind, clean(r["name"]), r["id"], code, clean(t.item_name(code))))
        rows: dict[str, list[int]] = {}
        for r in forge.options(t, "runeword", "", limit=500)["results"]:
            if not r.get("unavailable"):
                rows.setdefault(clean(r["name"]), []).append(r["id"])
        for name, ids in rows.items():
            self.entries.append(Entry("runeword", name, ids[0], None, "", tuple(ids)))
        for code, d in t.items.items():
            name = clean(t.item_name(code)).strip()
            if not name or _SKIP_NAME.search(name):
                continue
            self.entries.append(Entry("item", name, None, code, d.kind))
        self.by_name: dict[str, list[Entry]] = {}
        for e in self.entries:
            self.by_name.setdefault(fold(e.name), []).append(e)
        for f in [f for f in self.by_name if f.startswith("the ")]:   # "reapers toll" = "The Reaper's Toll"
            self.by_name.setdefault(f[4:], self.by_name[f])
        self._names = list(self.by_name)

    # ------------------------------------------------------------ items
    def find(self, text: str, kinds: tuple[str, ...] | None = None) -> Match:
        """What `text` names, among `kinds` (all when None)."""
        q = fold(text)
        if not q:
            return Match(how="none")

        def keep(es: list[Entry]) -> list[Entry]:
            return [e for e in es if kinds is None or e.kind in kinds]

        # A player's short name first: "shako" and "torch" are the uniques, not the plain Shako or the Torch.
        for cand in dict.fromkeys((q, _singular(q))):
            if cand in ALIASES:
                hit = keep(self.by_name.get(fold(ALIASES[cand]), []))
                if hit:
                    return self._pick(hit, "alias")
        for cand in dict.fromkeys((q, _singular(q))):
            hit = keep(self.by_name.get(cand, []))
            if hit:
                return self._pick(hit, "exact")
        # "ber" -> "Ber Rune", "perfect amy" -> "Perfect Amethyst": every query word starts a name word, in order
        qs = _singular(q).split()
        words = []
        for n in self._names:
            nw = n.split()
            if len(qs) <= len(nw) and all(any(w.startswith(x) for w in nw) for x in qs):
                words.extend(keep(self.by_name[n]))
        if words:
            # the shortest names first: "ber" is the Ber Rune before "Berserker Axe"
            best = min(len(fold(e.name)) for e in words)
            return self._pick([e for e in words if len(fold(e.name)) == best], "words")
        # a misspelling: of a short name ("shaco") or of a table name ("infinty")
        close = difflib.get_close_matches(_singular(q), list(ALIASES) + self._names, n=1, cutoff=0.8)
        for n in close:
            hit = keep(self.by_name.get(fold(ALIASES[n]) if n in ALIASES else n, []))
            if hit:
                return self._pick(hit, "close")
        return Match(how="none")

    def _pick(self, es: list[Entry], how: str) -> Match:
        # A unique and a plain base of the same name (a player saying "shako" means the unique, an alias
        # already took that): prefer the special item over the plain one only when the kinds differ.
        special = [e for e in es if e.kind != "item"]
        es = special or es
        # Two plain items of one name (PD2 keeps a second Phase Blade row): the one the forge makes, then the first.
        if all(e.kind == "item" for e in es) and len({e.name for e in es}) == 1:
            es = ([e for e in es if e.code in self._forgeable] or es)[:1]
        if len(es) == 1:
            return Match(es[0], [], how)
        return Match(None, es, how)

    def base(self, text: str, runeword: Entry | None = None) -> Match:
        """A base item (a plain weapon or armour) a runeword or an item is made on."""
        m = self.find(text, ("item",))
        if m.ok and self.t.items[m.entry.code].kind not in ("weapon", "armor"):
            return Match(how="none")
        return m

    # ------------------------------------------------------------ skills
    def skill(self, text: str, class_id: int) -> tuple[int, str] | list[tuple[int, str]] | None:
        """A skill of the class: (id, name); several equally good: the list; none: None."""
        skills = [(sid, clean(n)) for sid, n in self.t.class_skills(class_id)]
        q = fold(text)
        exact = [s for s in skills if fold(s[1]) == q]
        if exact:
            return exact[0]
        nick = SKILL_ALIASES.get(CLASS_CODES[class_id], {}).get(q)
        if nick:
            hit = [s for s in skills if fold(s[1]) == fold(nick)]
            if hit:
                return hit[0]
        elif len(q) <= 3 and any(q in nicks for nicks in SKILL_ALIASES.values()):
            # another class's short name ("bo" asked of a paladin): not a guess at "Holy Bolt"
            return None
        qs = q.split()
        words = [s for s in skills if all(any(w.startswith(x) for w in fold(s[1]).split()) for x in qs)]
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
            if cid != class_id and name and any(fold(n) == fold(name) for _, n in self.t.class_skills(cid)):
                hits.add((cid, name))
        return hits.pop() if len(hits) == 1 else None


# Players' words for a class ("my sorc", "the hammerdin"): a character is found by its class when it is the only
# one of that class in the Save folder.
CLASS_WORDS = {
    "Amazon": ("amazon", "zon", "ama", "javazon", "bowazon"),
    "Sorceress": ("sorceress", "sorc", "sorcy", "sorcerer", "sorceror"),
    "Necromancer": ("necromancer", "necro", "nec", "summoner", "summon necro"),
    "Paladin": ("paladin", "pally", "pal", "pala", "hammerdin", "hdin", "zealer", "smiter"),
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
        q = q[len(w):] if q.startswith(w) else q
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
