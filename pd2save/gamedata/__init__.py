"""Read-only game-data lookups and calculators over the installed build's own tables.

Each module answers one kind of question (items, cube recipes, monsters and areas, drops,
breakpoints) from `Tables` alone: no save file is opened. The ops in pd2save.ops wrap them;
the chat exposes them as read tools. Bad input raises ValueError (the ops turn it into Refused).
"""
