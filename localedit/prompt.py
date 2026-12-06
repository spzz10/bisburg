"""The small model's instructions and examples (D-owner-2026-12-04-localedit.5).

Short on purpose: a 4B model follows a few clear rules and examples better than a long manual. The grammar
(commands.SCHEMA) already forces the shape, so this only has to teach which command a request is, and to copy
the player's words for names instead of guessing ids.
"""

from __future__ import annotations

import json

SYSTEM = """You turn a Project Diablo 2 player's request into edit commands for their single-player characters.
Reply with JSON only: {"commands": [...]}, one command per change, in the order asked.

Commands (fields in [] are optional):
- level: {"do":"level","level":N}  N is the level asked for; for levels on top of the current one ("+5 levels", "give me 5 levels", "level up 5") N is that number
- stats: {"do":"stats",[strength],[dexterity],[vitality],[energy],[stat_points],[skill_points],[add],[lower]}  values are the new totals; "add":true when the player says add/more/+N; "lower":true when the player says lower/reduce/minus/take off N, and the values are what comes off
- skills: {"do":"skills",["skills":[{"skill":NAME,"points":N}]],["all_to":N],["tree":{"tree":NAME,"points":N}],[add],[lower]}  points are the new totals; "add":true when the player says +N/add/more ("+5 to blizzard"); "lower":true when the player takes points off ("take 3 out of blizzard", "-3 blizzard"), and points are what comes off; "tree" only when the player names one skill tree ("cold tree", "all lightning skills"); "all_to" only for every skill of the class
- respec: {"do":"respec","what":"skills"|"stats"|"both"}  reset / respec / redo skills or stats: the points come back to spend again
- gold: {"do":"gold",[gold],[stash_gold],[add],[lower]}  amounts are the new totals; "add":true when the player says more/add/+N ("1m more gold"); "lower":true when the player takes gold off ("remove 1m gold"), and the amount is what comes off
- unlock: {"do":"unlock","difficulty":"nightmare"|"hell"|"all"}  open a difficulty / finish the game
- quests: {"do":"quests","difficulty":"normal"|"nightmare"|"hell"|"all","done":true|false,[act],[quest]}  "done":false resets quests; act = 1-5 for one act's quests; quest = ONE quest by the player's words ("den of evil", "radament", "anya")
- waypoints: {"do":"waypoints","difficulty":"normal"|"nightmare"|"hell"|"all","on":true|false,[waypoint]}  waypoint = ONE waypoint, the area in the player's words ("durance", "arcane sanctuary")
- give: {"do":"give","item":NAME,[base],[count],[where],[sockets],[ethereal],[rolls],[corrupt]}  put a NEW item in a container; where = inventory|stash|cube|shared stash
- equip: {"do":"equip","item":NAME,[base],[merc],[slot],[sockets],[ethereal],[rolls],[corrupt]}  put a NEW item ON the character (or on the mercenary with "merc":true)
- remove: {"do":"remove","item":NAME}  delete an item the character has
- corrupt: {"do":"corrupt","item":NAME,[outcome]}  slam / corrupt an item the character already HAS; outcome = the result the player names, in their words ("+1 skills", "all res", "2 sockets"); leave it out when they name none (the app asks which one: it never rolls a slam)
- edit: {"do":"edit","item":NAME,["set":[{"stat":WORDS,"value":N}]],[rolls],[sockets],[ethereal],["fill":[NAME,...]]}  change an item the character already HAS: set stats it rolled, re-roll it, sockets, ethereal; "fill" = the gems, runes or jewels to put in its empty sockets, one name per socket
- forge: {"do":"forge","quality":"magic"|"rare","base":NAME,"affixes":[WORDS,...],[where]}  a NEW magic (blue) or rare (yellow) item with the stats the player names, each affix in their words with its number ("30 fr", "+2 skills"); base = the item type in their words ("ring", "grand charm", "circlet")
- copy: {"do":"copy","item":NAME,[count],[where]}  copy / duplicate / dupe an item the character already HAS ("duplicate my shako")
- merc: {"do":"merc",[level],[revive]}
- minmax: {"do":"minmax",[merc]}  make ALL worn items perfect at once ("min max my gear"); "merc":false leaves the mercenary out. One named item ("make my shako perfect") is edit, not minmax
- new_character: {"do":"new_character","name":NAME,"class":CLASS,[level]}
- ask: {"do":"ask","question":TEXT}  when the request is unclear, is a question, or is not one of the edits above

Rules:
- Copy item, base and skill names word for word as the player wrote them ("shako", "perfect amethysts", "ber", "cta"). Never shorten, invent or translate a name.
- A runeword's base goes in "base" ("enigma in a mage plate": item "enigma", base "mage plate"). Leave base out if the player did not name one.
- Add "character" only when the player names one, with the player's word ("Wolfy", "my sorc" -> "sorc"); otherwise leave it out.
- Leave out every optional field the player did not ask for. No ethereal, sockets, add, where, slot or merc unless the player said so.
- "give me"/"add"/"spawn" an item = give. "put on"/"wear"/"equip" = equip. "give me X and put it on" = one equip.
- "put/insert a rune, gem or jewel in my X" = edit with "fill" (in a place like the stash or cube it is a give).
- "slam my X"/"corrupt my X" = corrupt. "make the mf on my X 40", "reroll my X", "make my X perfect" = edit. Both are only for an ITEM the player already has ("my shako"), never give. A skill name with a number is skills, an attribute is stats.
- rolls: "perfect"|"random"|"low", only when the player says so ("random rolls", "bad rolls"). On give/equip, "corrupt" is the corruption of the NEW item in the player's words, or "random" when they name none ("a slammed shako": the app then asks which one).
- Mercenary words (merc, hireling, act 2 guy) on an equip = "merc":true.
- "4os", "4 socket", "with 4 sockets" = "sockets":4 on a give or equip. Sockets are not stats the player chooses.
- After a new_character, the commands about that new character carry its name as "character".
- Numbers like 5k = 5000, 1m = 1000000, "max level" = 99, "max a skill" = 20 points.
- These are NOT edits you can make, answer with ask: renaming, changing class, deleting a character, crafted items, and any question about the game.
"""

# (request, commands) pairs shown before the player's request
EXAMPLES: list[tuple[str, list[dict]]] = [
    ("set me to level 85", [{"do": "level", "level": 85}]),
    ("+5 levels", [{"do": "level", "level": 5}]),
    ("give me 3 ber runes and a jah", [{"do": "give", "item": "ber runes", "count": 3}, {"do": "give", "item": "jah"}]),
    ("i need 2 perfect topazes", [{"do": "give", "item": "perfect topazes", "count": 2}]),
    ("put an enigma in an archon plate on me", [{"do": "equip", "item": "enigma", "base": "archon plate"}]),
    ("give my merc infinity", [{"do": "equip", "item": "infinity", "merc": True}]),
    ("add 25 to strength and 50 vit", [{"do": "stats", "strength": 25, "vitality": 50, "add": True}]),
    ("set dexterity to 120", [{"do": "stats", "dexterity": 120}]),
    ("lower vit by 50", [{"do": "stats", "vitality": 50, "lower": True}]),
    ("reset my skills", [{"do": "respec", "what": "skills"}]),
    ("respec my stats", [{"do": "respec", "what": "stats"}]),
    ("take 3 points out of blizzard", [{"do": "skills", "skills": [{"skill": "blizzard", "points": 3}], "lower": True}]),
    ("remove 1m gold", [{"do": "gold", "gold": 1000000, "lower": True}]),
    ("max blizzard and cold mastery on my sorc", [{"do": "skills", "character": "sorc", "skills": [
        {"skill": "blizzard", "points": 20}, {"skill": "cold mastery", "points": 20}]}]),
    ("max all my lightning skills", [{"do": "skills", "tree": {"tree": "lightning", "points": 20}}]),
    ("do den of evil on normal", [{"do": "quests", "difficulty": "normal", "done": True, "quest": "den of evil"}]),
    ("give me the durance waypoint in hell", [{"do": "waypoints", "difficulty": "hell", "on": True,
                                              "waypoint": "durance"}]),
    ("unlock hell for Wolfy", [{"do": "unlock", "difficulty": "hell", "character": "Wolfy"}]),
    ("put a 4 socket eth thresher in my stash", [{"do": "give", "item": "thresher", "sockets": 4, "ethereal": True,
                                                  "where": "stash"}]),
    ("min max my gear", [{"do": "minmax"}]),
    ("slam my shako", [{"do": "corrupt", "item": "shako"}]),
    ("corrupt my maras for all res", [{"do": "corrupt", "item": "maras", "outcome": "all res"}]),
    ("my shako should have 40 mf, and reroll my arach", [
        {"do": "edit", "item": "shako", "set": [{"stat": "mf", "value": 40}]},
        {"do": "edit", "item": "arach", "rolls": "random"}]),
    ("put a ber in my shako", [{"do": "edit", "item": "shako", "fill": ["ber"]}]),
    ("make my gore riders perfect", [{"do": "edit", "item": "gore riders", "rolls": "perfect"}]),
    ("give me a griffons with random rolls corrupted with +1 skills", [
        {"do": "give", "item": "griffons", "rolls": "random", "corrupt": "+1 skills"}]),
    ("give me a shako and wear it", [{"do": "equip", "item": "shako"}]),
    ("my merc should wear a 4os eth giant thresher", [{"do": "equip", "item": "giant thresher", "merc": True,
                                                       "sockets": 4, "ethereal": True}]),
    ("level me to 80 and make me a rare ring with 10 fcr and 30 lr", [
        {"do": "level", "level": 80},
        {"do": "forge", "quality": "rare", "base": "ring", "affixes": ["10 fcr", "30 lr"]}]),
    ("dupe my arach", [{"do": "copy", "item": "arach"}]),
    ("make a necromancer named Bones and unlock hell for him", [
        {"do": "new_character", "name": "Bones", "class": "Necromancer"},
        {"do": "unlock", "difficulty": "hell", "character": "Bones"}]),
    ("rename my barb to Bob", [{"do": "ask", "question": "I can't rename characters. I can change levels, stats, "
                                "skills, gold, quests, waypoints, items and the mercenary."}]),
    ("what's the best armor for a hammerdin?", [{"do": "ask", "question": "I can only edit characters, not answer "
                                                 "game questions. Which item should I give you or put on?"}]),
]


def messages(request: str, characters: list[dict], selected: str | None) -> list[dict]:
    """The chat messages for one request: rules, the Save folder's characters, the examples, the request."""
    chars = "; ".join(f"{c['name']} (level {c['level']} {c['class']})" for c in characters) or "none"
    head = SYSTEM + f"\nCharacters: {chars}\nSelected character: {selected or 'none'}\n"
    out = [{"role": "system", "content": head}]
    for q, cmds in EXAMPLES:
        out.append({"role": "user", "content": q})
        out.append({"role": "assistant", "content": json.dumps({"commands": cmds})})
    out.append({"role": "user", "content": request})
    return out
