"""One request, start to finish but the write (D-owner-2026-12-04-localedit.4): the model's commands, the
grounding pass, then the commands tried on a copy of the Save folder (rehearse.py, .12). The app shows the plan's
lines, details and questions; the eval grades it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ground, llm
from .rehearse import Plan, rehearse
from .resolve import Ask, Resolver


@dataclass
class Understood:
    result: Plan
    commands: list = field(default_factory=list)   # the model's, before grounding
    grounded: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    seconds: float = 0.0
    error: str | None = None


def understand(rv: Resolver, request: str, selected: str | None, url: str = llm.DEFAULT_URL,
               strict: bool = True) -> Understood:
    chars = rv.characters()
    try:
        cmds, info = llm.ask(request, chars, selected, url)
    except llm.ModelError as e:
        return Understood(Plan(asks=[Ask(f"The model did not answer: {e}")]), error=str(e))
    try:
        return _read(rv, request, selected, strict, chars, cmds, info)
    except Exception as e:   # noqa: BLE001  a slip in the reading is a question, never a dead answer
        return Understood(Plan(asks=[Ask("I tripped over that request and changed nothing. Say it another way, or "
                                         "name the item, skill or number you want.")]), cmds, [],
                          [f"error: {type(e).__name__}: {e}"], info.get("seconds", 0.0), f"{type(e).__name__}: {e}")


def _read(rv: Resolver, request: str, selected: str | None, strict: bool, chars: list[dict], cmds: list[dict],
          info: dict) -> Understood:
    request = ground.slang(request)   # "ebotd" is an eth botd, for every reading after the model's
    g, notes = ground.ground(request, cmds, chars, rv.cat)
    # A request that is nothing but names the tables know ("jah ith ber", "shako arach soj") needs no reading:
    # one of each, whatever the model made of it (it drops a name of three, or asks which to edit).
    plain = ground.plain_requests(request, rv.cat)
    if plain and plain[0][0]["do"] == "give" and set(plain[0][0]) == {"do", "item"} \
            and all(c.get("do") in ("give", "ask") for c in g):
        names = rv.listed(plain[0][0]["item"])
        if len(names) > sum(1 for c in g if c.get("do") == "give"):   # the model left a name out
            where = {c["where"] for c in g if "where" in c}
            place = next(iter(where)) if len(where) == 1 else None
            g2, more = ground.ground(request, [{"do": "give", "item": n} for n in names], chars, rv.cat)
            g = [dict(c, where=place) if place and c.get("do") == "give" else c for c in g2]
            notes = notes + ["the request is a list of item names: one of each"] + more
    more = rv.unclaimed(request, rv.expand(g, request)) if g and not any(
        c.get("do") in ("ask", "import") for c in g) else []
    if more:   # an item a part of the request names and no command covers
        who = {c.get("character") for c in g if c.get("do") != "new_character"}
        # the character this request makes, else the one every command is for
        w = next((c.get("name") for c in g if c.get("do") == "new_character"), None) or (
            next(iter(who)) if len(who) == 1 else None)
        g = g + [dict(c, **({"character": w} if w else {})) for c in more]
        notes = notes + [f"an item the request names and the reading left out: {c['item']!r}" for c in more]
    plan = rehearse(rv, g, selected, request, strict)
    if plan.clash:   # the request was read: its question is the answer, no other reading of it
        return Understood(plan, cmds, g, notes, info.get("seconds", 0.0))
    # a new character whose name is taken: the name question is the answer, no other reading of the request
    taken = ground.NAME_TAKEN in notes
    if not plan.steps and not taken:
        # "i might max zeal", "20 corpse explosion on bonelord": skills by name with their points, of the one
        # character the request names, else the selected one
        named = ground._named_characters(ground.tokens(request), chars)
        who = named[0] if len(named) == 1 else selected
        if who and rv.skills_named(who, request):
            sk = [{"do": "skills", **({"character": who} if who != selected else {})}]
            p2 = rehearse(rv, sk, selected, request, strict)
            if p2.steps and not p2.asks:
                return Understood(p2, cmds, sk, notes + ["skills read from the request"], info.get("seconds", 0.0))
        # The model's reading gives nothing to do: it asked back, or wrote a command that came to nothing. A
        # request that is nothing but an item ("max roll max sockets trang armor", "20 full rejuvs", "i want
        # hoto") has no verb for the model to go by, and "delete the anni" it takes for a character. Read it
        # as that plain thing; it stands only when the tables know the name and the trial gives steps and no
        # question. The plan is shown before anything is made, as always.
        for alt in plain:
            # "rhyme in a troll nest": a runeword and the base it is made in
            inb = re.fullmatch(r"(.+?)\s+in\s+(?:an?\s+|the\s+|my\s+)?(.+)", alt[0].get("item", "")) \
                if alt[0]["do"] == "give" and "base" not in alt[0] else None
            if inb and rv.known(inb.group(1), request) and getattr(rv.cat.find(inb.group(1)).entry, "kind", "") == "runeword":
                alt = [dict(alt[0], item=inb.group(1), base=inb.group(2))] + alt[1:]
            if alt[0]["do"] == "give" and not rv.known(alt[0]["item"], request):
                names = rv.listed(alt[0]["item"])   # "shako arach soj": several names and nothing else
                if names:
                    alt = [{"do": "give", "item": n} for n in names]
                elif not rv.close(alt[0]["item"]):   # "enimga": a name a letter or two off stands, the plan shows it
                    continue
            g2, more = ground.ground(request, alt, chars, rv.cat)
            p2 = rehearse(rv, g2, selected, request, strict)
            if p2.steps and not p2.asks:
                return Understood(p2, cmds, g2, notes + ["the request read as a plain item request"] + more,
                                  info.get("seconds", 0.0))
    if not plan.steps and not taken:
        # "can my barb get lvl 95 n all wps" answered with a question: every part is a plain thing the app does
        # the model asked back, or made a character out of a request that names no class ("make me a spirit monarch")
        asked = bool(cmds) and all(c.get("do") in ("ask", "new_character") for c in cmds)
        parts = ground.simple_parts(request, chars) if asked else []
        if parts and all(c["do"] != "give" or rv.known(c["item"], request) for c in parts):
            g2, more = ground.ground(request, parts, chars, rv.cat)
            p2 = rehearse(rv, g2, selected, request, strict)
            if p2.steps and not p2.asks:
                return Understood(p2, cmds, g2, notes + ["the request read part by part"] + more,
                                  info.get("seconds", 0.0))
        # "my buddy has a griffons and i want one too": a sentence that wants something and names an item
        low = request.lower()
        if asked and re.search(r"\b(?:want|need|give|gimme|get|have|make|wish|like|love)\b", low) \
                and not any(w in ground.tokens(low) for w in ground.QUESTION_WORDS) \
                and not re.match(r"\s*(?:is|are|does|do|did|should|was|were|has|will)\b", low) \
                and not re.search(r"\b(?:know|tell|explain|wonder\w*|sell|trade|worth)\b", low):
            names = rv.named_items(request)
            if 1 <= len(names) <= 3:
                g2, more = ground.ground(request, [{"do": "give", "item": n} for n in names], chars, rv.cat)
                p2 = rehearse(rv, g2, selected, request, strict)
                if p2.steps and not p2.asks:
                    return Understood(p2, cmds, g2, notes + ["the items the request names"] + more,
                                      info.get("seconds", 0.0))
    if not plan.steps and not plan.asks:   # nothing left of the reading: say so, never an empty answer
        plan.asks.append(Ask("I could not read that as a change I can make. Say it another way, or name the item, "
                             "skill or number you want."))
    return Understood(plan, cmds, g, notes, info.get("seconds", 0.0))
