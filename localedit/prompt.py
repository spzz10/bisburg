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
- level: {"do":"level","level":N}
- stats: {"do":"stats",[strength],[dexterity],[vitality],[energy],[stat_points],[skill_points],[add]}  values are the new totals; "add":true when the player says add/more/+N
- skills: {"do":"skills",["skills":[{"skill":NAME,"points":N}]],["all_to":N]}
- gold: {"do":"gold",[gold],[stash_gold]}
- unlock: {"do":"unlock","difficulty":"nightmare"|"hell"|"all"}  open a difficulty / finish the game
- quests: {"do":"quests","difficulty":"normal"|"nightmare"|"hell"|"all","done":true|false}  "done":false resets quests
- waypoints: {"do":"waypoints","difficulty":"normal"|"nightmare"|"hell"|"all","on":true|false}
- give: {"do":"give","item":NAME,[base],[count],[where],[sockets],[ethereal]}  put a NEW item in a container; where = inventory|stash|cube|shared stash
- equip: {"do":"equip","item":NAME,[base],[merc],[slot],[ethereal]}  put a NEW item ON the character (or on the mercenary with "merc":true)
- remove: {"do":"remove","item":NAME}  delete an item the character has
- merc: {"do":"merc",[level],[revive]}
- minmax: {"do":"minmax",[merc]}  make every worn item perfect (perfect rolls, best corruptions, sockets); "merc":false leaves the mercenary out
- new_character: {"do":"new_character","name":NAME,"class":CLASS,[level]}
- ask: {"do":"ask","question":TEXT}  when the request is unclear, is a question, or is not one of the edits above

Rules:
- Copy item, base and skill names word for word as the player wrote them ("shako", "perfect amethysts", "ber", "cta"). Never shorten, invent or translate a name.
- A runeword's base goes in "base" ("enigma in a mage plate": item "enigma", base "mage plate"). Leave base out if the player did not name one.
- Add "character" only when the player names one, with the player's word ("Wolfy", "my sorc" -> "sorc"); otherwise leave it out.
- Leave out every optional field the player did not ask for. No ethereal, sockets, add, where, slot or merc unless the player said so.
- "give me"/"add"/"spawn" an item = give. "put on"/"wear"/"equip" = equip. "give me X and put it on" = one equip.
- Mercenary words (merc, hireling, act 2 guy) on an equip = "merc":true.
- After a new_character, the commands about that new character carry its name as "character".
- Numbers like 5k = 5000, 1m = 1000000, "max level" = 99, "max a skill" = 20 points.
- These are NOT edits you can make, answer with ask: renaming, changing class, copying or duplicating items, deleting a character, rare/magic/crafted items with chosen stats, and any question about the game.
"""

# (request, commands) pairs shown before the player's request
EXAMPLES: list[tuple[str, list[dict]]] = [
    ("set me to level 85", [{"do": "level", "level": 85}]),
    ("give me 3 ber runes and a jah", [{"do": "give", "item": "ber runes", "count": 3}, {"do": "give", "item": "jah"}]),
    ("i need 2 perfect topazes", [{"do": "give", "item": "perfect topazes", "count": 2}]),
    ("put an enigma in an archon plate on me", [{"do": "equip", "item": "enigma", "base": "archon plate"}]),
    ("give my merc infinity", [{"do": "equip", "item": "infinity", "merc": True}]),
    ("add 25 to strength and 50 vit", [{"do": "stats", "strength": 25, "vitality": 50, "add": True}]),
    ("set dexterity to 120", [{"do": "stats", "dexterity": 120}]),
    ("max blizzard and cold mastery on my sorc", [{"do": "skills", "character": "sorc", "skills": [
        {"skill": "blizzard", "points": 20}, {"skill": "cold mastery", "points": 20}]}]),
    ("unlock hell for Wolfy", [{"do": "unlock", "difficulty": "hell", "character": "Wolfy"}]),
    ("put a 4 socket eth thresher in my stash", [{"do": "give", "item": "thresher", "sockets": 4, "ethereal": True,
                                                  "where": "stash"}]),
    ("min max my gear", [{"do": "minmax"}]),
    ("give me a shako and wear it", [{"do": "equip", "item": "shako"}]),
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
