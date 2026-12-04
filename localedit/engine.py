"""One request, start to finish but the write (D-owner-2026-12-04-localedit.4): the model's commands, the
grounding pass, then the commands tried on a copy of the Save folder (rehearse.py, .12). The app shows the plan's
lines, details and questions; the eval grades it."""

from __future__ import annotations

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
    g, notes = ground.ground(request, cmds, chars)
    if g and all(c.get("do") == "ask" for c in g):
        # A request that is nothing but an item ("max roll max sockets trang armor", "shako"): the model has no
        # verb to go by and asks back. A name the tables know is asked for: a new one, shown before it is made.
        name = ground.bare_item(request)
        m = rv.cat.find(name)
        if m.ok and m.how != "close":
            g, more = ground.ground(request, [{"do": "give", "item": name}], chars)
            notes = notes + ["the request is an item's name: give"] + more
    return Understood(rehearse(rv, g, selected, request, strict), cmds, g, notes, info.get("seconds", 0.0))
