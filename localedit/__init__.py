"""localedit (BISburg, the app): edit Project Diablo 2 single-player characters by chatting with a small model on the player's own PC.

The model only turns a request into commands (`commands.py`, a fixed list, its output forced into that shape).
Code does the rest: `catalog.py` matches item, skill and character names, `resolve.py` turns each command into
pd2save ops and a line the player confirms, and pd2save writes (backup, re-parse, gamecheck). The Character tab
(`charview.py`, static/character.js) shows the character and takes changes by hand, the same way: tried on a copy
first, written by "Do it".

Imports pd2save (allowed: this is not discordbot/ or webui/). Standard library only, like pd2save, so it ships
with an embedded Python and nothing else.
"""

__version__ = "0.18.3"
REPO = "spzz10/bisburg"   # where releases (and the update check) are
