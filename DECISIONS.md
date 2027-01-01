# Decisions

Choices made in the app's behaviour, newest first, with the reason for each.

## After 0.44.1: an item the request takes from a place and puts on is the player's own

- "Take the griffons out of my stash and wear it" moved the player's Griffon's Eye to the inventory and then made and
  wore a new one: the commands run one after the other, so the place the request names was empty by then. The chat now
  remembers which items the request moved and where from, and wears that very item.
- When the request says the item is in a place ("put on the griffons from my cube") and no copy is there, and none was
  taken from it, the chat asks: the copies the character has elsewhere, a button each, or that there is none. The
  whole request waits for the answer, also its other parts: nothing is moved, deleted or made.
- "In my stash" counts as where the item is only when the request names the item once and without "a": "put a shako in
  my stash and equip a shako" asks for new items and still makes the worn one. "A shako from my stash" is the player's.
- "Remove the griffons from my stash and wear it" deleted the item and made a new one. A request that deletes an item
  of the player's and makes the same one to wear after it, or puts the item on and then deletes it, now does nothing
  and asks: wear it, or delete it. So "delete my shako and wear a new shako" is asked about too; that costs one more
  message, the other reading costs the item.
- When the request has already put on the copy from that place, one more of the same item is a new one, without a
  question: "wear the griffons from my stash and give my merc a griffons". So "wear both sojs from my stash" with one
  there wears it and makes the second, as the plan says.
- A button for one copy never makes a new item: when that copy is not found, the chat says so.
- Otherwise new items are made as before: no place in the request ("put my griffons on" with none owned), "a new" one,
  or one with other sockets, rolls or a corruption.

## After 0.44.1: the chat deletes an item only when a delete clause of the request names it

- "Remove the level requirement from my enigma", "never delete my torch" and "should i delete my torch" all planned a
  delete of the item, as nothing checked the model's remove command against the request. Every such command now
  passes one check before its steps are tried: the request needs a delete clause that is not negated, not a question,
  not taken back, and has the item itself as its object, as many times as the plan deletes. Otherwise that command
  plans nothing and the chat asks, with a "delete <name>" button. The request's other commands are still planned, so
  the question says which item is not deleted, not that nothing is.
- The check reads known wordings. Words it does not know after the item's name make it ask: one click costs less than
  an item. With "all", "every" or "both", so does a clause that keeps something it cannot tell ("but one").
- So some requests that were deletes are now asked about: "drop", "dump", "toss" or "throw" an item without "away" or
  "out" (they may mean a move), a request that ends in "?", and "delete 2 ber runes", which planned one.
- A question which copy goes is checked as well, and a remove command that fails the check is left out of the other
  questions' buttons: a button runs its commands without the words of the request.

## 0.44.0: a low-quality weapon's damage is 3/4 of its base's

- A new character's Hand Axe is low quality and does 2-4 in the game, but the tooltip, the character sheet and the
  damage numbers used the normal base's 3-6. Each end of a low-quality weapon's base damage (one-hand, two-hand and
  throw) is now 3/4 of the base's, rounded down, with a low end of at least 1. Enhanced and flat damage are added to
  that reduced base. The pages that describe a base, not an item, keep the base's own numbers.
- Where the rule comes from: the armour half (3/4 of the defense) was read from a save the game wrote. A save does
  not store a weapon's damage, so the weapon half is the game's documented rule for low-quality items.

## 0.44.0: a gold amount in groups of three digits is read as that amount

- "Set my gold to 1,000,000." was not read as a million because of the period that ends the sentence, and
  "1 000 000", "1.000.000" and "1'000'000" were read as several numbers or a small one. One rule now turns a number
  written in groups of three digits into its bare digits before any amount is read, whatever follows it. A single
  ".ddd" group before a unit stays a decimal: "1.250m" is 1,250,000 and "10.000 gold" is 10,000.
- Groups set apart by spaces are one number only when the last is "000". "2 500 gold" is left as two numbers on
  purpose: terse requests write two numbers side by side ("lvl 90 200 vit").

## 0.44.0: desecrations and rolls stop at what the item's save holds

- An amulet corrupted with Cannot Be Frozen was still offered the desecration with the same stat, which an item's save
  holds once, and then refused it with an internal stat name. Desecrations now follow the rule of corruptions below,
  checked on top of the corruption, also one made in the same change at the rolls picked.
- Spellsteel's corruption with Requirements -50% to -25% fits its save only from -40%, but the default was -50%, so it
  was refused unless a roll was given. An outcome is now offered over the rolls that fit. A roll left out takes the
  best value the save holds, and a note says so. A value that was asked for is still refused rather than cut, with
  the range that fits.

## 0.44.0: a corruption the item's save cannot hold is not offered

- Lightsabre already has Ignore Target's Defense, which an item's save holds once, but its corruption with the same
  stat was listed as available and then refused with an internal stat name. A corruption whose stats, added to the
  item's own, pass what the save holds at every roll is now left out of the choices, and asking for it is refused
  in plain words. The editor still refuses rather than guesses what the game would save: nothing is cut to fit.
  The share of slams that turn the item into a random rare counts only the outcomes that replace the item.

## 0.44.0: a word inside an item's own table name is part of the name

- "Ethereal edge" planned an ethereal "edge", "minion skull" went on the mercenary, "corrupted sorceress's ear" asked
  for a corruption and jumped to the sorceress, and "vidala's barb" was made for the only Barbarian. A word inside a
  table name of two words or more that the request spells in full (a plural last word counts) is now part of the name
  for the ethereal, mercenary, corruption and class-word readings. The same word outside the name reads as before:
  "eth ethereal edge" is ethereal, "give my barb vidala's barb" is the Barbarian's. Character names, places, slots,
  counts, sockets and rolls are still read from the whole request.

## 0.44.0: apostrophes and possessives read the same everywhere

- A curly apostrophe, a modifier letter or a prime is now a plain ' in the save search, the item names and every
  reading of a request, so "Mara’s" pasted from a web page finds what "Mara's" finds. An owner may be written
  "sorc's" (any case, also before a comma) or "Bess'": "give Bess' torch to whirly" moves her torch, and "a torch
  with 20 all res in Bess' stash" ends its rolls at "res". A short name's possessive counts too ("ik's armor",
  "bk's ring"). "+3 to sorceress' skills" is still a roll, not an owner. Moving still needs "my", "his", "her" or
  "their" in "put ... in my stash", because a new item's name may start with a possessive ("put Mara's Kaleidoscope
  in my stash").

## 0.44.0: "delete all" removes identical copies from the last one back

- "Delete all my super healing potions" with two potions planned one delete and then said the second was not found.
  Identical items are told apart by a number that follows their order in the file, given anew on each load, so
  deleting the first copy renumbered the others and the next step named an item that was gone. When a request says
  both, all, every or each, identical copies are now deleted highest number first, which leaves the numbers of the
  others as they were. The cut at 40 items a request and the reading of places ("in my stash") are unchanged.

## 0.44.0: a skill tree is a total or an add as its own clause says

- "Max fire tree, 1 point in teleport" added 20 to every fire skill instead of setting them to 20: only skills named
  one by one were read in their own clause, and a tree took "1 point in" from the other one. A tree is now read in
  the clause that names it, by the same rules, and a command with a tree and skills of different modes is split.
  When the clauses are not clear (the tree's name is in two that differ), the request is read as a whole, as before.
  "20 points in every fire skill" is still an add.

## 0.44.0: roll shorthand like "20/20 torch" is never a count

- "Give me a 20/20 torch" planned 20 torches, "20/20/10 anni" 10 and "5/5 fire facet" 5: the last number before the
  item was read as how many to make. Numbers joined by slashes are now blanked wherever a count is read (the
  request, a count the model wrote for a new item or a copy, digits in the item's name). A count beside them
  stays: "3 5/5 fire facets" is three. The values are not read as rolls: new uniques are made with perfect rolls
  anyway. Every other reading still gets the request as written.

## 0.44.0: "a sorc torch" is one item, not a list of two

- "A sorc torch" made the right Hellfire Torch and then asked "Which item do you mean? I read "sorc"": the list
  reading took the class word for an item of its own (the tables have a Corrupted Sorceress's Ear). In a list of
  item names a class word now belongs to the torch right after it ("sorc torch", "paladin hellfire torch"), so
  "anni sorc torch" is still two items. A class word with no torch after it means the text is not a plain list,
  and the model's reading stands.

## 0.44.0: a list of item names with a place puts every item there

- "Shako arach soj in my stash" failed with "I tripped over that request" when the model left a name out: the place
  was taken out of its set for the first item, so the second had none to take. The place is now read once and every
  item of the list goes there (inventory, stash, cube or shared stash). With no place, or two different ones, the
  list is planned as before, and a question among the commands gets no place.

## 0.44.0: asking for the level a character already has changes nothing

- "Level 96" for a level 96 character set its experience back to the start of the level, and the plan said it came
  "with the stat and skill points of the new levels". `Character.set_level` now keeps the experience when the level
  stays the same and the experience is inside that level's range; experience outside the range is still set to the
  start of the level, and a real level change works as before. The chat answers "<name> is level 96 already." and
  still plans the rest of the request. A level command that repeats the level of a character the same request makes
  is dropped without a question.

## 0.44.0: a new character whose name is taken is asked about, and nothing of it is planned elsewhere

- "Make a new level 90 paladin called PaladinHammerdi and put an enigma on him", when the folder already has a
  PaladinHammerdi, asked for another name but still planned the enigma on the existing PaladinHammerdi; "give him
  1m gold" went to the selected character. A name the save tool refuses ("Bad1") did the same in the trial. Now
  the grounding pass drops every later command meant for the new character (no character, its name, its class
  word or "him/her/it/them"), the chat tries no other reading of such a request, and the trial skips what follows
  a refused new character. The answer is only the name question; earlier commands and commands for another named
  character still stand.

## 0.44.0: chat magic and rare forging uses true item-level affix windows

- Chat magic and rare forging (`"magic ... with ..."`, `"rare ... with ..."`) built its candidate affix pool only
  from the highest item level and the affix-count boundary levels, missing lower-`maxlevel` affixes that stop rolling
  before those boundaries (such as `maxlevel` 20 or 41), and its failure messages read `MagicPrefix.txt` /
  `MagicSuffix.txt` affix levels (`alvl`) as item levels (`ilvl`), ignored upper item-level caps, and counted raw
  requested stats instead of distinct affixes when a multi-line affix satisfied more than one stat. `Resolver._forge_spec`
  now computes each legal affix's true contiguous `[first_ilvl, last_ilvl]` window on the base across `1..ilvl_max`
  and covers every legal affix in `charview.build_options` from highest `ilvl` down, and `Resolver._forge_why` reports
  true item levels, disjoint item-level windows, same-level incompatibilities, and deduplicated affix counts.

## 0.44.0: only identified gems, runes and jewels go in sockets, and only on identified items

- The game only lets an identified gem, rune or jewel be socketed, and only into an identified item. `pd2save`'s item
  editor now refuses inserting any filler into an unidentified item unless `identify: true` is in the same edit
  (applying `identify` before socket validation), refuses taking an unidentified non-compact stored jewel, gem, rune
  or stack as a socket filler, and keeps `stack_of` and min-max's owned-filler lists from touching unidentified
  items. Unsocketing (`fillers: []` or keeping a subset of existing `{"from": n}` children) and bare `sockets` count
  changes remain allowed so an outside save can still be recovered. In the Character tab's Edit item form, socket
  fillers and Make runeword stay disabled on unidentified items until **Identify** is ticked (while existing children
  can still be emptied), and the chat refuses to fill sockets on unidentified items and skips unidentified stored
  fillers.

## 0.44.0: Add-item search and the magic, rare or crafted builder list each base once

- The Character tab's Add a new item search and its Magic, rare or crafted base list showed two identical plain
  rows for Phase Blade, Boneweave and Troll Belt: each pair was the real dropped base (`7cr`, `uhn`, `utc`) beside
  a hidden non-droppable twin in the Season 14 tables (the two-handed Phase Blade `7cr2`, and the special-unique
  bases `rar` and `rbe`). A weapon or armor base whose `spawnable` cell is not above 0 (blank counting as 0) and
  whose shown name or string key (`namestr`) belongs to another weapon or armor base with `spawnable` above 0 is
  now treated as a hidden twin (`charview.hidden_twin`) and omitted from `charview.build_bases` and
  `App._creatable_entry`. A table set without these rows or without a `spawnable` column filters nothing. Uniques
  on those bases (Cage of the Unsullied, Band of Skulls), Wirt's Leg (no same-named dropped base; needed for the
  cow portal recipe), the chat, `pd2save`'s forge options, and items already on such bases in a save are unchanged.

## 0.44.0: a runeword weapon paired with a shield in one request takes a one-handed base

- Asking for a runeword weapon and a shield in one request ("hoto and spirit") picked the weapon's top-ranked base,
  often two-handed (Archon Staff for Heart of the Oak), so the second equip took the request's own first item off
  into the inventory and left only the shield held. For a non-mercenary, main-hand `equip` of a runeword with no
  named base and no kind word beside its name whose auto-chosen base would be a weapon, when another main-hand
  `equip` in the same request puts a shield (a shield unique, set or plain item, or a runeword whose base is a
  shield) on the same character, the base choice now narrows to the best one-handed weapon base (`twohanded` False)
  when one exists, regardless of command order. A single item ("hoto" alone), a named base or kind word
  ("hoto in an archon staff"), a two-handed-only runeword (Infinity, Insight), two bare weapon-or-shield runewords
  ("spirit and spirit"), mercenary equips, weapon set II, and Add a new item in the Character tab are unchanged.

## 0.44.0: a runeword's base is never auto-picked from a base the game never drops

- The runeword base list skipped a base only when its Armor/Weapons/Misc.txt `spawnable` cell read "0", but the game
  reads the cell as a number, so a blank one is 0 too. Two bases have it blank: the hidden two-handed Phase Blade (a
  second item named Phase Blade, code 7cr2) and Wirt's Leg. With no base named, the chat and the Character tab could
  take the hidden Phase Blade as the best base (a low-strength Paladin's Oath, Death, King's Grace and nine more
  runewords that take it), and the runeword reference listed both as bases. A blank `spawnable` now counts as 0, so
  neither is a candidate and the real one-handed Phase Blade is picked instead. A table set without the column keeps
  every base. A base the player names is unchanged ("black" in "wirt's leg" is still made in Wirt's Leg), and items
  already on these bases in a save read and edit as before.

## 0.44.0: "every skill" and skill names in the chat reach only the skill tree

- PD2 keeps some class skill slots off the skill tree (SkillDesc.txt page or row 0): the Barbarian's Sword, Mace and
  Spear Mastery, the Amazon's Avoid and Shattering Arrow, the Assassin's Blade Dance, and unused placeholders (two
  Amazon, one Barbarian, one Assassin, two Druid). "Max all my skills" filled them too, points the game never shows,
  and the chat matched their names ("sword mastery"). Setting every skill to a number
  now sets only the tree's skills and leaves an off-tree slot as it is, and the chat names and "+N to every skill"
  reach only the tree. Setting every skill to 0 (respec, Reset skills) still clears the off-tree slots.

## 0.44.0: an armory import keeps the points of a class skill the armory does not list

- The PD2 armory lists every Barbarian skill but Split Throw, so an imported Barbarian lost the points in it (8 or
  9 of a level 99 one's 98). The sheet does list every other class skill and the unspent points, and a
  level gives a known number, so what is missing from the sum is in the one unlisted skill on the tree: the import
  sets it to that (at most its Skills.txt `maxlvl`, the rest to spend) and says so in the report. That is a sum, not
  a guess. With two or more unlisted skills it is not known which holds the points, so they are added to spend; with
  nothing missing, no skill list, or an armory that lists the skill, nothing changes.

## 0.44.0: the chat reads "wizzy" as Wizardspike, and a short name typed as a possessive names its item

- The chat read "wizzy" as The Spirit Shroud; it is now Wizardspike, the dagger the name is used for. The chat also
  made a request's last word singular before matching it, so a short name typed as a possessive lost the player's own
  word: "arreats" became "arreat" and found only maps, and "templars" read only as Templar Coat. A typed word that is
  the possessive of an item's table name ("arreats": Arreat's Face) now names that item, and when the plain reading
  was one other item ("templars": Templar Coat) the chat offers both and asks which one, instead of switching
  silently from one item to the other. A plural that is a count ("bers", "tals", "shakos", "pbs") reads as before.

## 0.44.0: an imported magic item keeps an affix the armory names by its table key

- The PD2 armory names a magic item's prefix and suffix by their MagicPrefix/MagicSuffix.txt `Name` key ("Trainer's
  Grand Charm of Substinence", "Accursed Amulet of the Wolf"), and the game shows 92 of those keys as other text
  ("of Sustenance", "Cursing"). The import looked affixes up only by the shown text, so it found no row for such a
  name and saved the affix as 0: the imported item lost it from its name, got a wrong level requirement in BISburg and
  in the game (a Fungal Grand Charm of Substinence needed 42, not 53; an Accursed Amulet of the Wolf 11, not 45), and
  the report said the affix was not in the installed tables. Each affix id is now listed under its key as well as its
  shown text, and a name that is one row's key and another row's text is still settled by the item's stats. Items
  whose affixes were already matched get the same ids as before.

## 0.44.0: a runeword is named by its socketed runes, as the game does

- A runeword item was named, and its rolls read, by the 16-bit id in its save. A planner export (hiimpd2) saves other
  ids: its Spirit read as "Desire", Insight as "Lust", Infinity as "Lore", and Lore and Stealth as "runeword #20488" and
  "#20497", so Find in saves did not find them by name, the chat and the sheet's source labels named them wrongly, and
  Edit item and Perfect rolls read them against the wrong roll table. The game does not use the saved id to name the
  item: it takes the first complete Runes.txt row whose runes are the socketed runes, in order, and whose types take
  the base (D2Common ITEMS_GetRunesTxtRecordFromItem, the walk the forge already uses for the id it writes). BISburg now
  does the same (`forge.runeword_row_of_runes`, `Item.runeword_row`), and falls back to the saved id only when the
  sockets spell no complete row (a runeword this build disables, gems or jewels in the sockets). Nothing written
  changes: an edit keeps the saved id, an empty edit of a game-written item stays byte-identical, and game-written and
  forged runewords keep their names and rolls.

## 0.44.0: an item copied in memory keeps every decoded field

- Put on, the what-if check, item move and copy and the import carry work on a copy of the item, and each copy was
  built by hand from a few of its fields. The copy lost the rest: Put on and the what-if check did not see the level an
  automagic affix needs (a magic Targe with a level 42 automagic affix was put on a level 10 Paladin), the note for a
  charm moved into inventory rows 0-3 named its base ("Charm Small") and not the item ("Annihilus (Charm Small)"), and
  a copied item with socketed runes in their full form could return a key that the written file does not list. One
  helper, `Item.copy`, now copies every field, including any field added later. The copy has its own bytes (the
  position and the new GUID are written there), and `children=True` also copies each socketed item. Put on and the
  what-if check now refuse that Targe with the sheet's words ("needs level 42 (has 10)") and write nothing. What a move,
  copy or put-on writes does not change: the bytes still come from the item's own bytes and its socketed items.

## 0.44.0: a rolled cold length stops at its save width, so Baranar's Star and Winter can be forged

- Baranar's Star (`dmg-cold` 50-300) and the Winter runeword (200-320) could not be forged, and the item editor
  could not make them perfect: the forge's perfect cold length was the row's top, 300 or 320, and the stat that holds it
  (`coldlength`) has 8 save bits, so the save refused it ("does not fit the installed build's save width"). A
  property whose func 17 saves the roll itself as a stat (no par) now rolls only up to what that stat's save field holds,
  in every column set so an older item's edit fits too: for these two that is 255, the most an 8-bit field can hold,
  the largest cold length a saved item can carry. The cold damage keeps the row's own min and max ("Adds 50-300 cold
  damage"); only the roll range, its perfect end and the value an edit may ask for change. A value above it is refused
  as outside the range (50-255), and a range the save cannot hold at all is refused as before.

## 0.44.0: perfect rolls with a base upgrade also perfect the new base's defense

- An item edit that upgrades the base and asks for perfect rolls (`perfect` true, or naming `def`) now gives the
  upgraded base its top defense (maxac; on an ethereal item that x 1.25). Before, the defense kept the cube's place in the
  new range (Shaftstop to Boneweave: 419 of 419-489), so after Min-max gear upgraded a belt or gloves its
  next plan offered a second edit for the defense alone. `upgrade` without `perfect` still keeps the cube's place
  (D524.1), an explicit `def` roll still wins, and an enhanced-defense armour the cube maps above the new range keeps
  that value (not a roll, D595.1).

## 0.44.0: item requirements match the game's requirement check

- A requirement percent (Gore Rider's -25%, a Hel rune's -15%) is applied as the game does (D2Common 6FD76DB0,
  DATATBLS_ApplyRatio 6FD511E0): truncated toward zero, not floored. Gore Rider needs 94 Strength (125 - 31), not 93;
  Templar's Might 198, Tal Rasha's Howling Wind 84, Trang-Oul's Girth 91. The app said an item could be worn one point
  too early; a positive percent gives the same number as before. The search answers and base ranking use the same rule.
- The level requirement (D2Common 6FD76190) counts the item's own +single-skill stats (the skill's Skills.txt
  `reqlevel`) and +non-class-skill stats (`reqlevel` + 6, + 0 when the skill is the wearer's class), then adds the
  item-level-requirement stat. Pluckeye (+3 Cold Arrow) needs level 12, but 7 for an Amazon; a Druid's Crystal Sword with
  Barbarian warcries needs 36. A character's own item uses that character's class; a mercenary's or shared-stash item
  gets the +6, the game's non-player case.

## 0.44.0: set items show their partial-set bonuses, and Edit item personalizes

- An item's tooltip and the change preview show a set item's own partial-set bonus lists in the game's green,
  each with what turns it on, as the game's tooltip does: "(2 Items)" for a list that counts the set's items
  worn (SetItems.txt `add func` 2), the other set item's name for one that needs that item worn (`add func` 1),
  nothing for one that is always on. `Item.describe` keeps `set_lines` as it was and adds `set_requires`, one
  label per list. The tooltip also shows the roll range of a rolled base defense.
- A set item with no `add func` (Sazabi's Cobalt Redeemer, Sazabi's Mental Sheath) has every bonus list it
  saves always on, as D2MOO ItemMods.cpp gives them (`PROPMODE_SET`); the character sheet used to leave them out.
- **Edit item** personalizes an item as Anya's quest does: a name of 2 to 15 letters (the game's character-name
  rule, checked by pd2save), **Use <character>** fills in the character's own, and **Clear** takes the name off.
  An item that cannot be personalized any more (broken, no-sell) keeps its name read-only, but Clear still works,
  so a name is never stuck. The title reads "Hammy's Shako" ("Bess' Shako" for a name ending in s), as the game
  writes it; a grid tile keeps the bare name, where space is short.
- The change preview counts a new, changed or removed name, and a changed partial-set roll, as an edit of that
  item in place (one card, old and new), never as an empty preview or an item removed and another added.

## 0.44.0: move items between the grids and the shared stash's counters on the Character tab

- **Take** beside a shared-stash counter takes one of that item off the counter into the grid open now: a
  character's inventory, stash or cube (`stash_take`, the character and the shared stash written in one step), or
  a tab of that same shared stash (owner `shared` / `hc shared`, where `shared:<1-9>`: the one `SharedStash`
  object gets the item in its tab and pays for it from its counter, one file written). A character takes only
  from its own mode's shared stash, and a shared stash only fills its own tabs: the other mode is refused.
- The item a take makes is a stack of **one**. Season 14's tables make runes, gems, keys, essences and maps
  stackable (maxstack 50) and `build_item` with no quantity writes a full stack, so a take used to make 50 of an
  item for a counter that dropped by one. Fixed in `op_stash_take` itself, so the chat's "move the ber from the
  shared stash to my inventory" gives one Ber too.
- **Shared counter** in a selected item's Move to row (`stash_put` with `key`) and **To counters** under a grid
  (`stash_put` with `from_where`) put plain counted items back onto their counters, as PD2's currency tab takes
  them (`ops.stash_counter_of`): a stored or belt item, not socketed, personalized, ethereal, a runeword or an
  ear, compact or a normal identified item, and with **no stats**, so a magic, rare or corrupted map, a facet
  or anything with rolled stats is never flattened into a number. A stack adds its whole quantity; an old rune
  or gem stack item (`r01s`, `gpys`; ItemTypes `runs` / `gsm`) goes onto its single item's counter. A grid
  sweep moves only those items; the rest stays where it is and is counted in the plan line.
- All or nothing: every counter a put adds to is checked against the most it holds (`counter_max`: the game's
  9,999 in a Season 14 stash) before anything changes, and a put that would pass it is refused naming the
  counter, what it holds and what was being added, with no item moved. Not capped as `stash_currency add`
  does: capping there would delete the part that does not fit.
- The page offers these buttons only on what pd2save would take: `charview.view` marks each such item with
  `counter` and `counter_qty`, and `describe` runs the same checks (`SaveManager.stash_put_files` /
  `stash_put_plan`) as the write, so a refusal reads the same before and on Do it.

## 0.44.0: one-press Perfect rolls and Min-max gear on the Character tab

- A **Gear** row under the belt has **Perfect rolls** and **Min-max gear**. Both work without the model: the app
  works out one `minmax_apply` step (`/api/minmax`) on the character as the tab shows it, unsaved changes
  included, and the tab tries it as its own Step back; **Do it** saves it in one write with one backup, and Undo
  or Put back takes all of it back.
- **Perfect rolls** sets every variable roll of the worn items (weapon sets I and II), the inventory charms and a
  hired mercenary's worn items to its best, and nothing else. It does not use `minmax_plan`, which needs skill
  points in a main skill and only looks at the weapon set in use; a character with no skills can still have perfect
  rolls. An item the editor cannot change is left as it is; nothing to raise says so instead of adding a step.
- Perfect rolls never lowers a roll and never guesses one. A roll saved outside its range on the better side (an
  older season's pierce 5 where the range is now 3-4) stays as it is, and so does one whose value cannot be told;
  one saved below its range is raised. Why: "perfect" must never make an item worse than the player's.
- **Min-max gear** is the chat's `minmax_plan` for mapping (bases, perfect rolls, corruptions, desecration, socket
  fillers, the mercenary's items too) on the weapon set the doll shows. With no skill points to build around it
  says to spend them first rather than guessing a build.
- Why the tab's busy state (`S.busy = "plan"`) and not a plain request: while the step is worked out, Do it, Step
  back, Copy and Put back are off, and edits made meanwhile are queued. The step is thrown away if Discard all is
  pressed, another character is picked or the files change before it answers, because it was worked out on what
  was shown then. Skill clicks not tried yet are tried first, so Min-max builds around the skills on screen.
- `charview.check` accepts `minmax_apply` only in the planner's shape: 1-60 `{key, changes, merc?}` steps, each
  change checked as an Edit item change, plus a jewel forge spec as a socket filler (the planner's jewels made
  new). The plan line reads every key and change on the files first, so a stale step is refused before it runs.

## 0.44.0: interactive belt with capacity, potion moves, Full Rejuv fill, and Clear

- `Item.describe()` now flags beltable items (`"beltable": True`, driven by `ItemTypes.txt`) and `show` /
  `charview.view()` expose `belt_boxes` from `Belts.txt` for the worn belt (or the default 4 slots with no belt
  worn), so the Character tab's **Potions** row shows `Potions N/M` directly from the game's tables.
- The belt row accepts drag-and-drop (Move and Ctrl/Copy) for beltable items from character grids or the shared
  stash, and the item inspector adds a **Belt** button alongside Inventory, Stash, and Cube whenever the selected
  item is beltable (hidden for Move when already in the belt, shown for Copy).
- **Fill Rejuvs** fills all remaining empty belt slots with Full Rejuvenation Potions in one write and one backup
  (`item_add` with `where: "belt", fill: true`), disabled when the belt is full and refused with the belt's slot
  count if already full; **Clear** empties the belt in one write and one backup (`items_remove_all` with
  `where: "belt"`, backed by `_bulk_place` / `_stored_in` supporting `MODE_BELT`).

## 0.44.0: socketing a plain base forms its runeword in place, and a runeword's sockets can be cleared

- Filling every socket of an inferior, normal, or superior base with a valid runeword's runes in order now
  forms the runeword in place instead of leaving plain runes in the sockets. The base keeps its own stats
  (staffmods, automagic, superior bonuses, ethereal, and its existing base defense — matching the game, which
  does not re-roll or bump base defense when a runeword completes). The runeword's own rolls default to
  perfect and can be set or re-rolled in the same edit, and the Character tab adds a **Make runeword** picker
  that sets the socket count and fills the runes (preferring owned runes and stacks first).
- An existing runeword's sockets stay locked against direct socket or filler edits, and instead expose
  `clear_runeword` (**Empty sockets (the Hel + Town Portal recipe)**): it removes the runeword flag, ID,
  runeword stats, and runes (destroying the runes rather than returning them to inventory, matching the cube
  recipe) while keeping the socketed base intact and clamping durability to the base's effective maximum.
- Both directions pair into a single Changed card on the preview when the base stays in place, and worn
  character or mercenary edits still pass through the existing requirement checks so forming a higher-level
  runeword or clearing a stat-granting runeword on equipped gear is refused when requirements fail.

## 0.44.0: a character can be made hardcore or softcore

- **Make hardcore** / **Make softcore** on the Character tab is an ordinary pending change (`set_hardcore`): tried
  on the copy, saved by Do it with one backup, undone by Undo. Only the status byte's hardcore bit changes, and
  going hardcore also clears its "died" bit, since a softcore character that has died would otherwise become a
  dead hardcore one. Items, the personal stash, the mercenary, quests and the title stay as they are.
- Three refusals: the character is already in that mode; a dead hardcore character going softcore must be
  revived first, so the life refill stays in one place (Revive); and a character with items lying on its corpse
  must press **Take them back** before going hardcore, because a hardcore character has no corpse to pick up.
- The two shared stashes are separate files (`pd2_shared.stash`, `pd2_hc_shared.stash`), each with its own stash
  gold. Nothing moves between them: the switched character simply plays with the other one, and what lies in the
  first stays there for the characters of that mode. A missing hardcore stash file is made by the game.
- The **New character** form gets a **Hardcore** tick. The chat does not read "hardcore", "hc" or "softcore" on
  purpose: the model's commands are unchanged, and a word in a sentence should never decide a character's mode.

## 0.44.0: a New character form that needs no model, and one naming rule for every new save

- **New character**, under the character list, takes a name, a class and a level (1 to 99) and sends the same
  `new_character` command the chat would, straight to the plan: the model is not asked, so it works while the
  model is still downloading or loading, and the setup card now says which parts of the page work without it.
  Refusals (a bad or taken name, tables still loading) come on the plan card, as for the chat; the page does not
  keep its own copy of the name rules.
- Copy, new character and create now get the new file's place from one check: no save of that name in any
  letter case, none BISburg keeps copies of (Backups would otherwise put the deleted one back over the new one),
  and not `CON`, `PRN`, `AUX` or `NUL`. An armory import picks and suggests its name around the same names and
  refuses them with the reason and a free name.
- The Windows names are refused only where a new file is made, not in the general name check: that one runs
  when a save is opened, and a save already called `Con.d2s` must still open and edit.
- A preview runs on a throwaway copy with no backups of its own, so it used to pass a name that Do it then
  refused. The copy now knows the real folder's backed-up save names, for this check only (its Backups list and
  deleted-characters list stay empty).

## 0.44.0: mercenary revives never deadlock, misfitting gear stores itself on type or level change, and the item inspector handles quivers and weapon set II

- Reviving or renaming an existing mercenary without changing its type or level no longer checks its worn gear
  or refuses when its saved level is above a lowered character's level: a dead mercenary wearing a broken item
  or relying on set bonuses can always be revived, matching NPC resurrection in town.
- Changing an existing mercenary's type or level now moves any worn item that no longer fits (including items
  whose Strength or Dexterity requirements fail once another worn item comes off) into the character's
  inventory or personal stash, largest first, instead of refusing until every item is taken off by hand. If
  there is no room in the inventory or stash, the change is refused before writing anything. The Character
  tab's pending plan names what will move.
- Item descriptions now include table-driven wearable `slots` (from `ItemTypes.txt`, covering PD2 quivers as
  well as weapons, armor, rings and amulets) and `merc_acts` (the mercenary acts that can wear that base).
  In the Character tab's item inspector: PD2 quivers show **Wear** (and **Give to mercenary** for Act 1
  Rogues), **Give to mercenary** is hidden for items the current mercenary cannot wear, **Put on** follows
  Weapon Set II when swap II is open and fills an empty second ring finger before replacing the first ring,
  and a dead mercenary blocks drag-drop and disables take-off buttons beside an inline **Revive** button.
- **Put on** always names the open I/II tab for a hand item, as a drop on the doll does: left out, the operation
  uses the set the save was left on, which put a Set I weapon on Set II for a character saved on swap.
- A dead mercenary's worn items cannot be dragged off (they stay selectable for **Revive** and **Edit item**).
- Only the tables decide what is a quest item for wearing (`Misc.txt` quest), never item flag bit 0: the game sets
  that bit on ordinary items a hireling wore, so gear taken off a mercenary could otherwise never be put on.
- A type or level sent unchanged with a revive or rename (the same type id, the same level) counts as no change:
  no level cap, no gear check.

## 0.44.0: Find in saves, under the character list

The search box under the character list looks through every character (inventory, stash, cube, worn, belt,
mercenary, corpse, Iron Golem, socketed items) and both shared stashes, their counters too, and one click on a hit opens its
character on the Character tab with the grid, doll or counters it is in and the item picked. A shared stash's hit
opens the selected character when it plays with that stash, else the first that does (none: the list says so). It
reads the saves only, so it works while the game runs, and it reads them as the Character tab shows them: with its
unsaved changes, on the copy the tab already keeps, so a hit's place is where the item now is. A player's short
name finds what it names ("soj", "cta", "wss"), a set or group name its pieces ("tal rasha", "organs"). Fixed in the
search the chat uses too: a `.d2s` copied or renamed in Windows (the name inside it is not its file's) is skipped as
the character list skips it, so it no longer shows the same items twice under the old name; a Save folder with no
softcore shared stash yet no longer lists it as unreadable; the hardcore shared stash's counters are searched.

## 0.44.0: Copy makes a second character from the open one

A second character could only be made by copying its `.d2s` in Windows and pressing **Name it**, which kept every
item's id, so the two saves held pairs of items with one id: BISburg never makes such a pair when it copies one item.
The Character tab now has **Copy** next to **Backups**: a small row takes the new name, and **Make the copy** writes
the new save at once. It is one press and not a pending step, because it changes nothing the tab shows: the open
character stays as it is, so there is nothing to try on a copy first, and the copy is made from the saved file (the
press is off while there are unsaved changes). It is refused, with nothing written, for a name the game does not
allow, for one a save in the folder already has in any letter case, for CON, PRN, AUX and NUL (Windows keeps those
names for itself), and for the name of a deleted character BISburg still keeps copies of: its Backups would list those
copies, and Put back could write one over the new character. The copy has everything the character has (level, stats,
skills, quests, waypoints, gold, hardcore and died marks, corpse, mercenary, Iron Golem), but every item gets a new
id, as **Copy to** gives one item: its own, its mercenary's, every corpse's items and the Iron Golem's item, including
the full items (jewels) socketed in them. Compact runes and gems, ears and bit-25 items keep their bytes.
**Copy to** and the what-if copy now renew the ids of socketed jewels too. It is not an Undo step: Undo never deletes a save, and an earlier Undo kept would undo a change the player did not
just make. The `.key`/`.ma0`-`.ma3`/`.map` files are not copied: the game makes them again for the new name.

## 0.44.0: a character that died shows the items on its corpse, and one press takes them back

A save keeps what a character wore when it died in a corpse block after its item list, and the game gives it back
when the corpse is picked up in town. The Character tab read only the item list, so such a character showed empty
slots and no word about where the gear was. It now shows one line under the header with how many items lie on the
corpse (their names in the button's hint) and **Take them back**. Two rules: when the character wears nothing now,
the items saved as worn go back on the slots the game saved them on, unchanged; when it wears something now (and
for any corpse item not saved as worn) they go into the inventory, else the personal stash, largest first, never
the cube, a shared stash or a slot. A save with more than one corpse is read as one list, so an item for a slot
already filled, or one that cannot be held with the other hand's item (a shield beside a two-handed weapon), is
stored instead of worn: the game refuses a save that wears both. The line of the pending change counts what really
moves and names what stays. An item that finds no room stays on the corpse, and the change is refused with
the words to make room when nothing fits, or when something does not fit and the save holds more than one corpse
(only a single corpse is rewritten). Socketed items stay in their item, the died mark is left alone (Revive is its
own button), and the preview lists each item as moved from the corpse. The chat does not have this step.

## 0.44.0: Edit item renames a rare or crafted item, and repairs, recharges and identifies it

An item imported from the PD2 armory as rare or crafted gets a default two-word name and a note to change it in the
item editor, yet **Edit item** had no name control. It now shows the item's two name words as two lists, holding only
the words the game can give that base (a word an outside save holds that is not on the list stays as it is until
another is picked). **Repair** shows only when the item has lost durability or is broken, and **Recharge skills** only
when a charged skill has spent charges, so neither can be ticked to change nothing. Repair is off while **Ethereal**
is ticked: the game never repairs an ethereal item, and making one ethereal already fills its durability.
**Identify** shows for an unidentified item, so it can then be worn; an unidentified set or unique item that holds
the game's own roll values for identification (format 105) is left to the game, with the reason shown.

## 0.44.0: open the Save folder the game wrote last, switch Save or game folders, and keep backups per folder

An install under `Program Files` can have two Save folders: `<Diablo II>\Save` and the copy Windows keeps in
`%LOCALAPPDATA%\VirtualStore` for a game started without administrator rights. BISburg used to open the
VirtualStore copy whenever it held any character, so a player whose newer games went to `<Diablo II>\Save` saw
characters from years ago. Now it opens the folder holding the character the game wrote last (`<Diablo II>\Save` on
a tie). Under the character list, **Change** takes another Project Diablo 2 folder, and when the install's other Save
folder also holds characters, **Use that one** switches to it; a folder picked there stays picked on the next start,
and picking another game folder forgets it. Both refuse while the Character tab has unsaved changes, and a game folder
without a Save folder yet is refused without closing the one open now. Each Save folder keeps its own backups and its
own record of what BISburg last wrote, so a same-named character or shared stash in the other folder never shows up
in **Backups**, **Not in the Save folder any more**, or the "did you play?" warning. The backups made before this
stay with the Save folder those builds opened.

## 0.44.0: read-only saves still preview cleanly, protected Save folders warn up front, and failed writes stay retryable

Copying a read-only `.d2s` or `.stash` file into the throwaway preview folder used to keep its read-only bit, so
trying a change crashed the preview instead of showing what would happen. Now the throwaway copy is always made
writable, while the real save check refuses to write a read-only file up front (before creating a backup or touching
another file) and names the exact file(s) to clear in Windows Explorer. When the `Save` folder itself cannot be
written to (for example under `Program Files` without administrator rights, or blocked by Controlled folder access),
BISburg checks write access once on open, shows the reason and a **Check again** button in the sidebar (and in the
status chip) without mislabeling a full disk or brief file lock as a protected folder, and keeps a waiting plan in
place when **Do it** fails before writing anything so the player can fix access and press **Do it** again without
redoing the request.

## 0.44.0: a character or shared stash no longer in the Save folder can be brought back from its backups

A character deleted (or renamed) in Windows, or a shared stash file that went missing, left its copies in BISburg's
backups with no way to reach them: the Backups list was reached only from a file that was still there, and a Put back
never makes a file again. Now the character list has a collapsed **Not in the Save folder any more** section for
characters BISburg kept copies of, and its Backups button opens their list; a missing shared stash is reached from a
character of its mode. Nothing is ever recreated without that explicit Put back press. It brings back that one file
only, from the copy picked: the other files the same change wrote stay as they are now, since putting them back would
undo later play on files that are still there, and putting back a stash never writes the other mode's stash. When that
change also wrote other files, a warning says so first: an item it moved between them may then be in both. Undo after
it does not delete the file again (its backup has no earlier copy of it, and BISburg never deletes a save file); Undo
says so and clears itself. A save renamed in Windows still holds its character, so that name is not listed as gone.

## 0.44.0: Undo puts back every file of the last change in one write

Undo used to put back each file of the last change on its own. When a change had moved an item between a character
and the shared stash and one of the two files was held by another program, the other went back alone, so the item
was doubled or lost until the next Undo. Now Undo writes every file of the change in one write: all of them go back
or none do, a failed write is put back as it was, and the press makes one backup (one Backups row). A file the change
made (it had no earlier copy) is left as it is and named, and a character deleted in Windows since is not made again
and is named; a press that can only meet such files clears Undo instead of failing every time. The warning that a
file changed since names the hardcore shared stash as such.

## 0.44.0: the change preview shows defense, empty-socket, ethereal, quantity, and base-upgrade edits

The "What changes, from what to what" preview used to compare items by name, place and stat lines alone, so an edit
that changed only base defense, empty sockets (`0 -> N` or `N -> 0`), ethereal state, stack quantity, or durability
did not appear as a changed item, and upgrading a unique or set item's base in place split into a removed item and a
new one. Now those attributes are part of the item comparison and card summary, and in-place base upgrades (and
rare/crafted renames) pair into a single **Changed** card showing the old-to-new transition for base, defense, sockets,
ethereal state, quantity, durability, and requirements. When choosing a base upgrade in **Edit item**, the stack
**Quantity** control now updates its maximum and clamps its value to the upgraded base's limit, matching **Sockets**.

## 0.44.0: a character that loses its Horadric Cube gets back what was inside it, and keeps one cube

The game cannot open a cube page without a cube, so an item left in there with no cube was lost to the player. Now
deleting a character's Horadric Cube, moving it to another character or the shared stash, or moving every item of the
grid that holds it to another file takes what was inside the cube out into the character's inventory (charms in the
rows where they count) or else its stash, largest items first, in the same write; the result names where each went.
When there is no room for all of them, nothing is written and the reply says how many items need room. A character also
keeps one cube, because a second does nothing: copying a cube to a character that has one, or moving one to it, is
refused, and **Move all** to such a character moves everything else and leaves the cube where it was (as it already
did for a move into the cube). A character's own cube still moves between its inventory and stash, and a whole
inventory can still go to a shared stash tab and come back. A cube page that holds items but has no cube (a save made
elsewhere) now says to add one so the game can open them.

## 0.44.0: a save renamed in Windows can take its file's name in one press

A save whose file was renamed or copied in Windows keeps the old name inside it, and neither the game nor BISburg
opens a save whose name is not its file's. The character list used to say so and stop there. Now such a save has a
**Name it ...** button that writes the file's name into it (a backup is kept first, and the usual checks run before
anything is written). The file's name wins over the old one because the player chose it; giving the file back its
old name still works too. A file name the game does not allow gets no button, only the reason. This write is not an
Undo step and is not in the Backups list: putting the copy back would write a save whose name is not its file's,
which every write refuses, so the press could never be undone that way. The game makes the character's other files
(.key, .ma0-.ma3, .map) again for the new name, so they are left alone.

## 0.44.0: Add a new item takes a runeword's base by name, and class-only runewords no longer dead-end

In the Character tab's **Add a new item** search, typing a base beside a runeword's name (in either order, with or
without words like "in a": `spirit monarch`, `monarch spirit`, `spirit in a monarch`, `cta crystal sword`) now lists
that runeword in that base first, leaving out bases that cannot hold it (too few sockets or the wrong item type).
Picking it makes the runeword in that exact base instead of the character's automatically chosen one; typing the
runeword's name alone still gives the same list as before. Only a word that names one base exactly does this: a word
that names many bases (`enigma armor`, `spirit sword`) still gives the same first row as before, the runeword in the
best base the character can use, so pressing Enter makes what it made before. When the whole search is an item's own
name (`spirit ward` is a unique), that item stays first and the runeword in that base comes right after it. When no
base is given and a runeword's bases all belong to
another class (such as Chaos on a Sorceress), BISburg now picks the best base for any class instead of answering
"Which base should ... be made in?", a question the Character tab had no way to answer (in chat, giving one now works,
and equipping it still refuses with the ordinary class reason).

## 0.44.0: a new or imported character arrives with a Horadric Cube, and one can be added

The cube is a quest item, and BISburg made no quest item, so a character it made or imported had no cube and nothing
could ever be put in its cube page: the armory does not show the cube, and a new character never played Act II. Now
a new character whose plan has Normal Act II done (the act where the game gives the cube) gets one in its inventory,
or its stash when the inventory is full, and an armory import gets one the same way, with a note in the preview
saying so. When neither place has room nothing is added and nothing fails. The imported cube's item id comes from the
character's name, not from chance, because the preview promises the same file as the import. The cube can also be
added by hand (**Add a Horadric Cube** on an empty cube page, the item search, or "give me a horadric cube"), one per
character and never into a shared stash, because the game gives one and a second does nothing. Every other quest item
is still not made: each belongs to a quest's state, which a plain copy would not follow.

## 0.44.0: the Character tab moves or deletes every item of a grid in one change

Emptying a full stash into the shared stash, or clearing an inventory of junk, took one drag or one **Delete item**
per item: dozens of changes, each its own **Step back** and its own backup. Under the open grid (inventory, stash,
cube or a shared stash tab) a row now offers **Move all** to another place and **Delete all**. Each is one change,
tried on the copy like any other, written by one save with one backup when you press **Do it**, and taken back with
one **Step back** or **Undo**. It is one operation rather than a list of single moves because a list could fail half
way (the fortieth item finding no room) and leave the grids in a state you did not ask for, and because forty steps
would bury the change in the list. A move is all or nothing: when one item finds no room, nothing moves and the
refusal says how many would have fitted. Larger items are placed first, so a few small ones do not block a big one,
and charms still go to the inventory's bottom four rows, where they count. The Horadric Cube never goes inside the
cube: moving an inventory into the cube leaves the cube where it is and says so, and putting a cube into the cube
by any other way is refused too (a copy into the cube used to write a cube inside the cube). **Delete all** keeps the
Horadric Cube and quest items, which are hard or impossible to get back in the game; it says which ones stayed.

## 0.44.0: a Character-tab change is tried as fast with forty unsaved changes as with one

On the Character tab, each change used to take longer the more unsaved changes came before it: with forty of them a
single move took several seconds, because BISburg copied the Save folder again and replayed every change from the
first one. Now the copy the tab tries changes on is kept from one change to the next, so a new change runs only
itself and the answer comes as quickly with forty unsaved changes as with one. Opening the stats window or an item's
editor reads that same copy instead of making another. The copy is made afresh whenever the result could differ: the
save files changed (**Do it**, **Undo**, **Put back**, or the game saved), the game's tables were read again after a
Project Diablo 2 update or another game folder was chosen, an earlier change was taken back or changed (**Step back**,
**Discard all**), or a change was refused. That copy is thrown away, so it is no longer flushed to disk after every
change; the real save files are written, backed up, flushed and checked exactly as before. The check that a save holds
nothing the game would refuse also no longer works out the names of runes and jewels in sockets that pass it, which
made every change on a character with socketed gear slower.

## 0.44.0: a save write that fails half-way puts back what it wrote, and says so when it cannot

Some changes write two save files at once, such as moving an item between a character and the shared stash. If the
second file could not be written (another program holding it for a moment, or a full disk), the first file was put
back with a plain copy, and if that copy failed too the page still said nothing was written, while an item could be in
neither file or in both. Now a file another program holds for a moment is tried again a few times (at most about
three quarters of a second); a full disk is not. The files already written are put back one by one, each in the same
safe way as a normal write. If one of them still cannot be put back, BISburg names it, says it kept the change and the
others did not, and keeps **Undo** for it; **Put back** in Backups returns it too. **Put back** says when only part of
it was put back, instead of "Nothing was put back".

## 0.44.0: a Project Diablo 2 update made while BISburg is open is followed

When the launcher updates Project Diablo 2 while BISburg is open, BISburg now reads the game's new tables by itself,
as it already did at start-up, within about twenty seconds of the update finishing. It waits until the game files have
stopped changing between two checks, so it never reads a half-written update. Until the new tables are read, **Do
it**, **Undo** and **Put back** write nothing and say why, because with the old tables BISburg could misread what the
new build saved and call a good save damaged. The waiting change, the Undo and the selected character are kept, and
the Character tab shows the character again with the new tables once they are read.

## 0.44.0: Add a new item finds what players call an item and makes it for the character as the tab shows it

The Character tab's **Add a new item** search now lists first what the chat would take the words for: a short name
(`shako` is Harlequin Crest ahead of the plain Shako, `soj`, `cta`, `wss`), a kind of item beside a set's name
(`ik armor`, `trang gloves`), and every piece of a set or group (`tal rasha`, `uber keys`, `organs`). Items the game
keeps several rows of under one name show the line that tells each apart (all eight Rainbow Facets, both Arm of King
Leoric rows), and those lines can be searched (`cold die facet`). A small typo still offers the item meant (`shaco`).
Plain rings, amulets, charms, jewels and quest items are no longer offered, because the game only makes them magic
and adding one always failed. The new item is made for the character as the tab shows it, unsaved changes included: a
Hellfire Torch rolls the character's own class skills instead of always Assassin, and a runeword's base is picked with
the strength the character has with its gear plus the stat points it still has to spend.

## 0.44.0: Edit item keeps sockets and corruptions in step and offers class and skill rolls as choices

In **Edit item**, picking a corruption that adds sockets sets the socket count and socket pickers to match, so the two
can no longer disagree. A roll that is a choice (a class or a skill, as on a Hellfire Torch) is offered as a list of
its choices instead of a bare number, and **All perfect** leaves it as chosen, since a choice has no best value.

## 0.44.0: belt potions above a smaller belt go to the inventory, stash or cube

Taking off, deleting or replacing a worn belt with a smaller one now moves the potions in the rows the new belt does
not have into the character's inventory, then stash, then cube (when it has one). Before, they were left in belt rows
the new belt does not have. When there is no room for all of them, the change is refused with a plain message and
nothing is written.

## 0.44.0: a save that does not open can still be put back from its Backups

A character that does not open now has a Backups button in the list, and the Character tab shows its read error with
Backups and Read again. The same goes for a shared stash that is damaged. A renamed save (whose inside name differs
from its file name) gets no Backups button because renaming the file back is the fix. The backups are the way back
after a damaged save, so they must be reachable exactly then. Putting one back still goes through the same warn and
confirm steps, and a copy that does not open is refused with a plain message and nothing is written.

## 0.44.0: Edit item updates sockets and corruptions for upgraded bases and checks worn gear requirements

Picking an upgraded base in **Edit item** now updates the socket cap, socket pickers, corruption outcomes, and
corruption-odds note to match the upgraded base (and the plan line names the upgraded base's real corruption lines), so
upgrading and socketing or corrupting in one edit offers the new base's higher socket counts and corruption rolls.
Saving an `item_edit` on worn gear or an inventory charm now checks equipped requirements across the active and swap
weapon sets (and mercenary gear rules on a mercenary edit) via a fast requirement-only pass, refusing edits that break
a previously active item or raise an edited item's level, strength, or dexterity requirements above what the character
or mercenary has, while leaving mid-respec edits that do not raise requirements allowed and letting the Character tab
automatically spend unspent stat points when that covers the strength or dexterity gap.

## 0.44.0: respec, level-up, quest rewards and carried gold stay within save bit-width limits

Respecs clamp returned unspent skill points at `255` and stat points at `1,023` (the `.d2s` bit-width ceilings) instead
of failing when a character already holds unspent points, and the respec plan line notes the cap and how many points
were added. Leveling up checks the `maxhp`, `maxmana` and `maxstamina` save limits before modifying the character,
clamps `statpts` and `newskills` gains at their save ceilings, and raises current life, mana and stamina by the
level-up delta without lowering gear-inflated pools. Quest rewards clamp unspent skill/stat points and the Potion of
Life's `maxhp` gain at the save ceiling while preserving gear-inflated hitpoints. Carried gold refuses values outside
`0` to `33,554,431` with a plain message (noting PD2's `5,000,000` in-play cap and stash gold's `2,147,483,647` limit),
and the Character tab's Gold input caps at `33,554,431`.

## 0.44.0: unsocketed gems and runes land in the first container with room, and min-max socket swaps no longer crash

Unsocketing or replacing a gem, rune or jewel in **Edit item** now tries the character's inventory, personal stash and
cube in order (and for a shared-stash item, its own tab followed by the other shared tabs) instead of failing whenever
the inventory is full or the item lives in a shared stash. The preview simulates the same placement after removing any
stored fillers or depleted stacks taken by the edit, so a full-grid swap works and the plan line names the actual tab or
container where each removed filler lands. In `pd2save`, `op_minmax_apply`'s helper was renamed to `_place_unsocketed`
so it is no longer shadowed by the shared multi-place `_place_first` method.

## 0.44.0: when Windows cannot say whether Diablo II is running, BISburg treats it as running

If `tasklist` fails, BISburg assumes Diablo II is running and saves nothing. A refused save can be pressed again; a save
the game overwrites on exit cannot be undone. The check reads the output as bytes, so it works on every Windows language.

## 0.44.0: a backup with a damaged record stays listed and restorable

A backup whose `meta.json` record is damaged or cut short is still listed and restored, with its save files, checksums,
time and change name read from the folder itself. The record is now written in one step (flushed to disk and renamed
into place) so a crash cannot cut it short. A folder with no `meta.json` is still skipped as an unfinished backup. The
backups are the way back after a crash, so they must survive one.

## 0.44.0: the Character tab reads the files again when Diablo II is closed

When the game goes from running to closed, the tab reads the character and its shared stash again, so it never shows
the save from before the play (new items, level, gold, a hardcore death). Unsaved changes are tried again on what the
game saved, and any that no longer work are dropped with the reason, the earlier ones kept.

## 0.44.0: the item editor desecrates a corrupted amulet

The item editor desecrates an amulet with the outcomes and chances pd2save reads from the installed tables (the
highest amulet corruption tier). Only a corrupted, not mirrored, not yet desecrated amulet qualifies, or one
corrupted in the same change. A failed desecration (the game's random rare replacement) is not made, as with slams.

## 0.44.0: Character-tab changes made while one is tried are queued, and skill clicks keep their character

A drag, click or new item made while a change is being tried used to be ignored. It now waits its turn and is tried
next, as its own Step back; if it is refused, the reason is shown and the ones after it are dropped with a note.
Skill clicks stay with the character they were made on: picking another character puts them in the plan as that
character's line. An answer that comes after another character was picked, or the files changed, is not drawn but
tried again. Do it never saves a plan without the player's last skill clicks: it tries them and asks for Do it again.

## 0.44.0: when the files change under unsaved Character-tab changes, the ones that still work are kept

The game saving (also on close), an Undo or a chat Do it can make one unsaved change no longer work on the files. The tab used to drop every unsaved change then. Now the changes before the one that fails are kept and tried again, and that one and the ones after it are dropped (they may depend on it), with the reason shown. If the first change is the one that fails, all are dropped as before. The chat's plan cards are unchanged.

## 0.44.0: the item editor upgrades a unique or set item's base

**Edit item** offers an Upgrade select for a unique or set item (not a runeword): only the targets the installed CubeMain upgrade recipes reach (pd2save's `options.upgrades`), with each base's level and attribute needs. Every roll is kept; the defense keeps its place in the new base's range and durability is the cube's roll (pd2save D524.1/D762.1), so the Defense roll input is off while an upgrade is chosen. The recipe's own mods are added and named in the plan line ("upgraded to <base> (the cube recipe adds: ...)"). The ingredients are shown but not taken. Runewords and items that are not unique or set get no upgrade row; an item on its highest base says so. The chat and `prompt.py` are unchanged.

## 0.44.0: a Character-tab Do it that stops partway keeps the changes it did not save

When a Do it from the Character tab stops partway (a refused step, a locked file, the game started, a bug), the changes
that were not saved stay in the tab and are tried again on the files as they are now, instead of being thrown away with
the plan. Press Do it again once the cause is sorted out. Undo still puts back what was saved.

## 0.44.0: the shared stash's counters card sets every changed counter in one change

"Try these counts" is now one change however many counters you typed a number into. It writes the shared stash once and
keeps one backup, so the Backups list shows one row per Try, and filling many counters is no longer refused as more
than 40 changes.

## 0.44.0: unsaved Character-tab changes are not lost to an accidental tab close, reload or Quit

Closing the tab, pressing F5 or pressing Quit used to drop tried-but-unsaved Character-tab steps (and a pending skill
click) silently. The browser's own leave dialog now appears while any are pending, and Quit asks first. The
self-update's automatic reload is never blocked, and cancelling the leave keeps BISburg running. The chat's own plan
cards are deliberately not guarded: asking again is cheap and nothing was tried by hand. Discard all and a save drop the unsaved steps even when reading the character again fails.

## 0.44.0: a dead hardcore character shows as dead and can be revived from the Character tab

A hardcore character that died (status byte bit 0x08 with the hardcore bit 0x04) used to be listed like any other and
nothing could bring it back. The Character tab head now says "dead (hardcore)" and has a **Revive** button; the
character list adds " · dead" after the hardcore tag. Revive clears only bit 0x08 (the well-known way to make the
save playable again; a save edit, not a game mechanic) and refills current life, mana and stamina to their maximums,
as a fresh start in town has. Everything else, including the corpse and mercenary data, is left as it is. A softcore
character is refused ("only a hardcore character stays dead"), as is one that is not dead. This is the Character
tab only: the chat's "revive" stays the mercenary's and prompt.py is unchanged.

## 0.44.0: putting back a copy puts back every file its change wrote; the shared stash has its own Backups list

A change that moves an item between two files (from the shared stash to a character, or from one character to
another) is one write, and the copy kept before it holds both files. The Backups card used to put back only the
character's file: putting Bob back to before "Move Enigma: shared stash tab 1 -> inventory" took the Enigma
from Bob while the stash still lacked it, so the item was lost; the other way round it was doubled. Now putting
back such a copy puts back every save file that copy holds, in one write (all or nothing), so an item the change
moved is neither lost nor doubled, and Undo afterwards brings all of them back. A character no longer in the
Save folder is not recreated. Each row says what else it puts back ("Also puts back: Alice, the shared
stash"). Before writing, BISburg warns when a file it would write was saved by the game since BISburg last
wrote it, when BISburg changed another file of that copy again since (putting it back undoes those changes
too), or when a character of that copy is gone; "Put back anyway" goes on. A copy that holds only the
character's file is put back as before.

The card's head has a switch between the character and the shared stash of its mode (the hardcore shared stash
for a hardcore character), so a deleted or edited stash item can be got back from any earlier copy, not only by
the last Undo.

## 0.44.0: Step back takes back everything one Try added

Step back on the Character tab used to remove only the last line. It now removes the whole group the last Try
added (for example Level and Gold from one "Try these numbers", or every counter from one "Try these counts").

## 0.44.0: a request that mixes a total and an add adds only where its own clause says so

The reader used to decide add or lower once per command: one add clause anywhere ("1 point in teleport") made
every skill or attribute of the command an add, so "max blizzard" became "+20". Now the request is cut into
clauses (at a comma, ";", "and", "then", "also") and each is read on its own: a total ("max", "maxed", "set",
"= N", "to <number>"), an add (an add word, a "+", points put in) or a lowering; a clause that says none takes
the mode of the clause before it ("max smite and holy shield"), else of the one after it. A skills or stats
command is split, one command for each mode, only when the request has a total clause and an add or lowering
clause, every skill or attribute of the command is found in one clause, and it does not put "the rest" of the
points anywhere; otherwise it is read as before. When the model writes both gold and stash gold, each amount
is read only in its own clauses (those naming the stash, bank or shared are the stash's). While the plan is
tried, a skills command no longer fills in a skill that another skills command of the request names.

- "max smite and holy shield, 1 point in charge": "Smite 20, Holy Shield 20" and "Charge 0 + 1 = 1".
- "max blizzard, 1 point in teleport", "max blizzard and put 1 point in teleport", "set blizzard to 20 and
  +1 teleport": "Blizzard 20" and "Teleport 0 + 1 = 1".
- "max bo, 1 point in each warcry" (written as Battle Orders 20): "Battle Orders 20", no add.
- "set str to 156, put 50 points into vit": "strength 156" and vitality 50 added.
- "give me 5m gold and 1m more in the stash": "gold 5,000,000" and "stash gold 0 + 1,000,000 = 1,000,000".

"dex 150 and 100 more vit" is left as it is (both added): it has no clause that says a total.

## 0.44.0: raising Vitality or Energy adds max life, stamina and mana, as spending stat points does

`set_stats` (the Character tab and the chat) now moves max life and stamina by CharStats LifePerVitality and
StaminaPerVitality per Vitality point, and max mana by ManaPerMagic per Energy point, and the current value rises
by the same amount (a raise never lowers it, so gear-inflated values survive). The plan line names it ("vitality 25 -> 300, max life 420 -> 970"). A raise after a
respec or a lowering gives back what the lowering took. An explicit maxhp, hitpoints, mana, stamina (and so on)
given in the same call replaces only that number; the other one of the pool still moves. A number a save cannot hold is refused in a plain sentence.

## 0.44.0: the item inspector copies into shared tabs and to other characters, by toggle or Ctrl-drop

The old "Copy into" row became a "Copy (this one stays where it is)" checkbox. While it is on, the Move to,
Shared tab and Give to rows copy instead (Give to reads "Copy to") and the Wear row is hidden. Holding Ctrl
while dropping an item on a grid copies it too, and the red ghost also refuses the item's own cells. The
toggle is not a draft: it resets on another character, Do it, Discard all and Reload. Mercenary-worn items,
doll slots and the belt never copy. With the toggle on, dragging that selected item onto a grid
copies it too, while other items still move unless Ctrl is held.

## 0.44.0: an unexpected error keeps Undo for what was saved and is written to errors.log

A bug in the middle of a plan used to lose the record of the steps already written, so Undo was gone for
them. Now `apply()` remembers the saved steps first, says "BISburg hit a bug (Type: message)" with what was
saved (the same "Already saved ... Undo puts those back" wording), and writes the traceback (never the request)
to `errors.log` in the data folder (else %TEMP%, 256 KB rotation) for a bug report. Undo treats an unexpected
error on one file like a locked file: it stays for what is not back yet. A failing request or `/api/state`
answers a 500 with the same pointer to the log. The page no longer stops polling when BISburg does not
answer: it shows "BISburg stopped", retries every 5 s and recovers (not after Quit); a state error shows a
"BISburg error" chip; Undo with no answer says "BISburg did not answer." The chat's Do it and the page's other buttons now say when BISburg did not answer instead of hanging.

## 0.44.0: the Character tab keeps what you typed until you try it; an empty number box changes nothing

Every redraw of the tab (clicking an item, another stash tab, a refused "Try this") rebuilt the page and threw
away numbers and picks that were typed but not tried yet. Now each such control (level, attributes, gold,
mercenary, stash counters and their search, the item editor's rolls, sockets, ethereal, quantity, corruption
and per-socket picks, the add-item search) remembers its saved value, and a redraw puts a differing entry
back, keyed by character and item so nothing leaks across them. An entry is dropped when the saved number under
it changed meanwhile, and it is forgotten on Discard all, Reload, another character, a successful Do it, a
backup put back. A made item clears only the add-item search; other drafts stay. An emptied Level, attribute or gold box now means "unchanged" instead of
adding a step (also the Item level box of the build card). Step shapes sent to the server are unchanged.

## 0.43.3: the reader repairs what the 4B model drops or repeats with the 0.43.2 prompt (prompt unchanged)

The model's fresh answers to the recorded sentences (0.43.2 entry below) lost values that the request writes
in plain words. Each is now read back from the request in `ground.py` after the model, the way gold, counts and
sockets already were; the prompt and the grammar are not changed, so nothing new is asked of the model.
- Level: a level the model wrote that the request does not contain ("bonelord to 88" -> 8, "my sorc is level
  99" -> 3) is replaced by the request's one level number ("level 99", "lvl 95", "to 88"). Left alone when the
  model's number is in the request ("+5 levels") or the request has two level numbers.
- Skill written as a tree: a tree the request does not name as one (no "skills"/"tree"/"tab" after it, no
  "all"/"every" before it) is the skill of that name: "max zeal", "max frozen orb", "max bo and ww", "max bone
  spear and 1 into bone armor". Two such commands for one character are one skills command. A tree word with
  no points for it in the request is dropped when the request asks for other things ("2 sojs" written as a
  maxed tree "soj"). The resolver takes a tree's bare name written as a skill ("max cold") as that tree when
  no class has a skill of that name. Skills commands whose every skill the request does not name are dropped
  once another names one ("max blizzard" was written with seven more skills).
- Gold: a gold command without an amount takes the request's one amount ("give whirly 3m gold", "i want 1m
  gold on Phasinghydravid"); one amount that the request puts in the stash ("put 20m in my stash", "10m in the
  shared stash") is the stash's gold.
- Repeats: a new item the model wrote word for word again counts once, unless the request names the item that
  many times ("3 of each key" was three gives of 3 keys of each kind, "the full trang set" six sets).
- Refusals: "roll me a new zon called Jabby" answered with a refusal is the new character (a create word, one
  class, "called/named" a name not taken). A request that is a heading and a list ("high runes: ber, jah,
  cham, zod") is read as the list when the model asks back.
- Smaller ones from the same recordings: "equip spirit in my off hand" takes the left hand; "the ancients
  quest" beside "all waypoints in nightmare" is that quest (the "all" is the waypoints'); "reset larzuk on all
  difficulties" read part by part is every difficulty; "strength 200 and dex 150 on bonelord, vit 300 on
  whirly" gives each attribute to the character its clause names; "20 corpse explosion on bonelord" reads the
  skill for the character named; "insight eth thresher" is an ethereal base; "all stats to 500" sets the four
  attributes; "take off my rings" takes off both; "two 4os monarchs" counts two.
- Check: the kit's recordings with the 0.43.2 prompt, replayed through this code: 1,174 of 1,176 (0.43.2 code
  1,132), nothing that passed before fails. Left: m-054 ("max smite and holy shield, 1 point in charge", card
  #1723) and s-067 "two 4os monarchs": the plan makes both monarchs with 4 sockets as one "Add 2 x" step, the
  same form the kit expects for "6os pb x2", while that sentence's expectation lists two separate gives.

## 0.43.2 (checked, no change): the 4B model on forge and copy requests; every recording made again

- The real 4B model (Qwen3.5 4B Q4_K_M, temperature 0) answered the 0.36.0 requests the way the app expects:
  "level me to 90 and give me a rare ring with 30 fr, 20 cr and 20 life" -> level 90 + forge rare ring
  ["30 fr", "20 cr", "20 life"]; "duplicate my shako", "dupe my helm", "clone my shako and put the copy in the
  cube", "2 copies of my amulet in the stash" (count 2, where stash), "dupe my amulet 3 times" -> copy; "give me
  5m gold and a magic amulet with 30 lr" and "max gold and a blue ring with 30 pr" -> gold + forge magic. The
  guards hold: "give me a shako" and "level 99 and give me a shako" stay a plain give of Harlequin Crest, "give
  me a ring" stays a give (the app asks for stats). All 14 pass; the plans match the ones checked for 0.36.0.
  (A third stat of "10 dex" needs item level 56, where a rare ring has 4+ affixes: the app asks for one more,
  as decided in 0.33.0, so the recorded sentence uses "20 life".)
- No prompt, grammar or guard change from this check.
- Every recorded sentence (1,189) was asked again with the 0.43.2 prompt and grammar (they had changed in
  0.36.0, 0.37.0, 0.39.0 and 0.40.0). The fresh answers are worse on requests this card did not touch:
  with the 0.43.2 code they pass 1,132 of 1,176 graded sentences, the old answers 1,175. Seen in the answers:
  - a level next to a character name loses digits: "bonelord to 88" -> level 8, "Whirly lvl 95" -> 5,
    "my sorc is level 99" -> 3, "level up bonelord to 90" -> 10 (the "+5 levels" example is the likely pull);
  - "max <skill>" is written as a skill *tree* ("max zeal" -> tree "zeal"), so the app asks which tree;
  - gold for a named character or the stash loses the amount or the character (`add`/`lower` instead of
    `stash_gold`): "give whirly 3m gold" asks how much;
  - one command repeated: "3 of each key" -> 9 of each, "full trang set" -> six sets, "max blizzard" twice;
  - "roll me a new zon called Jabby" and "high runes: ber, jah, cham, zod" get a refusal.
  These need prompt or guard changes, which the owner decides; they are not made here.
- One app miss on the old answers too: "max smite and holy shield, 1 point in charge" plans Smite 1 + 20 = 21,
  the "point in" of charge making the whole request an add.
- Eval expectations brought up to decided behaviour: holdout h-sk-1 "20 points into zeal and fanaticism" is an
  add (0.37.0: points put in go on top). The private kit's sets got the same for its "N points in" sentences,
  "copy my torch" (a copy since 0.36.0) and "magic amulet with +3 fire skills" (a forge since 0.36.0).

## 0.43.2 (checked, no change): the 4B model reads one quest, act or waypoint right; the prompt stays

- The real 4B model (Qwen3.5 4B Q4_K_M) was asked the 0.13.0 requests: "do den of evil on normal", "give me
  the Durance waypoint", "reset act 2 quests on nightmare", "redo anya on nm", and seven more like them
  ("give me the durance wp on nm", "redo radament on hell", "finish act 3 quests on normal", "all hell
  waypoints", "reset all quests on nightmare", "do the countess on normal", "turn off the arcane sanctuary
  waypoint"). Every answer was the expected command and gave the expected plan line, so the quest and
  waypoint prompt lines are not changed.
- For a waypoint with no difficulty word the model writes `"difficulty": "all"`; the resolver already makes
  that the character's highest opened difficulty ("Durance of Hate Level 2 waypoint (hell) on"), so the
  prompt is not changed for it.

## 0.43.2: a socket fill uses the player's own unique jewel of the same row, not only the same name

- "put a rainbow facet in my shako" (once a row is chosen) takes a Rainbow Facet the character holds in its
  inventory, stash or cube when it is that same row, and makes a new one only when none is held. Before, a held
  facet was never used: the items listing names it "Rainbow Facet (Jewel)", which never equalled "Rainbow Facet".
- The match is by the UniqueItems row (`unique_id`), not the name, so a held cold-on-death facet is never put in
  for a chosen poison-on-level-up one. The same holds for every name with several rows (Arm of King Leoric,
  Cyclopean Roar, Akarat's Devotion). The save library's item listing now carries `unique_id` for unique items
  (an added field; the app's copy of pd2save only, bisburg.com has no socket fill that needs it).
- The plan line names the row and says it is the player's own: "socket 1: Rainbow Facet [100% Chance to cast
  level 37 Blizzard when you Die] (yours, from the stash (0,10))".
- The choice list (one line per row, numbers do not narrow it, "these N fit what you said") is unchanged: a
  held facet does not settle which row the player means.

## 0.42.0: "Which one?" buttons show where each copy lies and how it differs

- Each copy's button says where it lies and how it differs from the other copies of its name:
  "Harlequin Crest (Shako) (stash 2,10): 133 def, Physical Damage Taken Reduced by 4%, eth". The place is
  the container with the item's grid position, the same 0-based x,y the save library's listing uses, so
  the numbers match the rest of the app; a shared-stash copy reads "(the shared stash, tab 2 at 0,4)".
- What differs: the defense when the copies' defenses differ, then the first lines not on every copy (two,
  or one after a defense), then the sockets and "eth" when those differ. A copy without sockets or not
  ethereal says nothing of it, to keep the buttons short. A per-level line ("+75 to Life (Based on
  Character Level)") is the same roll on a character and in the shared stash, so it never counts as a
  difference. A copy alone of its name gets no stat part.
- Past 8 copies the question says how many were left out ("The first 8 are below, and 2 more are not: to
  pick one of those, click it in the Character tab."). It does not suggest typing a roll: a roll in a
  request makes a new item, not the one the player has.

## 0.43.0: the Character tab lowers attributes the game's way; Reset stats and Reset skills buttons

- A Strength, Dexterity, Vitality or Energy number brought down in "Level, attributes, gold" is sent as the
  game's respec of that attribute (`respec {lower: ...}`), the same operation the chat's "take 20 out of vit"
  uses: the points come back to spend and max life, mana and stamina drop with Vitality or Energy (CharStats
  LifePerVitality, StaminaPerVitality, ManaPerMagic). Raised numbers and the points to spend stay `set_stats`.
- The class's starting attributes (CharStats) are the inputs' minimum. A number below it is refused on the page
  with the class's base named, and pd2save refuses it too. A save that already holds an attribute below the base
  (edited elsewhere) keeps its number untouched; it is only refused when lowered further.
- "Reset stats" (in the attributes card) and "Reset skills" (in the skill tree card) push `respec {stats}` and
  `respec {skills}`. The preview line is worded by one function (`charview.respec_words`) for the chat and the
  tab, so both say the same refund; it now also names the max life or mana change ("max life 935 -> 875").
- The trial on a copy, the preview, "Do it" and Undo are unchanged.

## 0.41.0: items for the shared stash go to the first shared tab with room; a full inventory offers the stash

- "Shared stash" in give, make, forge, move and copy now means tabs 1 to 9 in order (`shared:1,...,shared:9`),
  and the item goes to the first tab with room. It used to always mean tab 1, so a full tab 1 refused the request
  even when the other tabs were empty. The trial pins the step to the tab it used, so the write goes to that same
  tab and the plan line names it ("in the shared stash (tab 2)").
- When no tab has room the reply says so once ("no room for a 2x2 item in any shared stash tab (1-9)"), instead
  of listing all nine tabs.
- An item the request puts in the inventory without naming a place (give, forge, copy) that does not fit there
  gets a question with "Put it in the stash" / "Put it in the shared stash" buttons. Each button sends the same
  request with that place in it. A request that names the inventory itself is still refused as before, because
  the player chose that place.
- The Character tab's "make" names its tab itself and is unchanged.

## 0.40.3: "a torch with 15 all res on pal" ends the rolls at the character

- The "with ..." rolls ended only at "on/for my ..." (or the/his/her/<name>'s), so "put a hellfire torch with 15
  all res on pal" read the stat as "all res on pal" and refused it, with or without a "Which one?" question.
  Now "on", "for" or "onto" followed by a character of the Save folder ends them too. One place
  (`_asked_stats`), so a "Which one?" choice carries the same rolls as a request with no question.
- A character word here is strict: the whole name, the start of it (3 letters or more), or a class word
  ("pal", "sorc") of a class the Save folder has. Not the chat's close-spelling or part-of-a-name matching,
  so a stat word cannot pass for a name.
- Clash between a stat and a character name (the card said to ask; nobody reads questions on it, so the
  conservative rule): a word a game stat line ends with after "on"/"for" ("on striking", "on attack", "when
  struck", "per kill", ...) never ends the rolls, even when a character is called that. Such a character is
  still found as the receiver by the model's "character" field; only the clause end ignores the name.
- The model's grammar and prompt are unchanged.

## 0.40.2: "rare charm with 20 life" says charms are only magic and offers "Make it magic"

- When a rare (or crafted) request names a base word that matches no base of that quality but does match magic
  bases ("charm"), the chat says "A charm can only be magic, not rare." with one "Make it magic" button. The
  button sends the same forge command with quality magic, so it keeps the affixes and the character and goes on
  to "Which base for the magic item?" exactly like "magic charm with 20 life".
- Crafted is included as well: the same line handles it and the answer is just as true (no crafted charms).
- A word that names no base at all still gets "I don't know a base called ...". A named rare-less base
  ("rare grand charm") keeps the existing "I can't make that: ... It can be magic." reply.

## 0.40.0: "take 3 out of blizzard" and "remove 1m gold" take the amount off

- Skills and gold have a "lower" flag, like attributes: take/remove/minus/reduce/drop/... wording or a "-3"
  beside the skill or gold, with no "set" and no "to <number>", takes the number off what the character has
  ("Blizzard 10 - 3 = 7", "gold 3,000,000 - 1,000,000 = 2,000,000"). Before, the number became the new total,
  so "remove 1m gold" with 500k gold was an increase.
- It stops at 0 and says so ("not -500,000: 0 is the least gold there can be").
- "spend" is not a lowering word: spending points is putting them in. "drop 5 points into blizzard" stays an
  add (points put in), and "set blizzard to 3" / "lower blizzard to 3" stay a new total.

## 0.38.1: a fall back to the processor is not kept forever; the Speed line says why it fell back

- When the model's start failed on the graphics card and it fell back to the processor (or to part card, part
  processor), offload.json kept that placement for that card for good: a driver crash once, or memory another
  program held, meant slow answers from then on. Now the fallback is saved with its time and a start count;
  after 5 starts or 3 days the card is tried again. A success saves "gpu" again; a card that still fails goes
  straight back to the placement that worked, so a retry costs one failed load and no more.
- Placements saved before this version carry no time, so they are retried at the next start.
- A placement that is the usual one for the card (part card, part processor for a card smaller than the model
  needs) is not a fallback and is never retried.
- The Speed line no longer says "too big for your card's memory" when the card crashed: it names a driver
  crash or a card that ran out of memory (from llama-server's log), and that BISburg tries the card again.
## 0.38.0: a roll or socket count out of range asks with one button instead of refusing

- "a torch with 30 all res", "set my torch res to 30", "a cap with 6 sockets" and "give my shako 6 sockets" said
  the range and stopped. Now the same answer carries one button, "Yes, with All Resistances 20" or "Yes, with 2
  sockets", that sends the same request with that roll at the end of its range (or the most sockets), every
  other roll as asked. Nothing changes without the click, as with the magic/rare affix ask.
- A number under the range offers the bottom the same way ("2 all res" -> 10).
- Several rolls out of range in one request get one question and one button that fixes all of them, not one
  question after another.
- An owned item's button is pinned to that copy, so the click changes the item the question was about.
- A new unique or set item asked for more sockets than it can have is still made without them, with the counts
  it can have on the plan's line (unchanged): that path never refused.

## 0.37.1: one name, several rows (Rainbow Facet): the choices and the plan say which

- "give me a rainbow facet" and "put a rainbow facet in my shako" both ask with one button per row, each
  naming the line that tells it apart (the skill it casts and when). A row the request's words settle
  ("cold die facet") is made at once, as before.
- A number in the request no longer narrows the rows: "put 2 rainbow facets in my shako" offered only the two
  poison facets, because their line "+37 poison damage over 2 seconds" holds a 2. Players write counts there,
  not a row's numbers; the skill and element words tell the rows apart.
- When the request's words narrow the rows, the question says so ("these 2 fit what you said") instead of
  only "the game has 8 of that name" above two buttons.
- A filled socket's plan line names the row, as a give's line already did: "socket 1: Rainbow Facet [100%
  Chance to cast level 37 Blizzard when you Die] (new)". Before, every choice planned the same-looking line.

## 0.36.0: resist shorthand, magic and rare items inside longer requests, and copies of items

- In a named affix, "fr", "cr", "pr" and "lr" are the fire, cold, poison and lightning resist lines, and
  "max life" / "max mana" are the "+N to Life" / "+N to Mana" lines. "lr" used to mean light radius: players
  write lr for lightning resist in item talk ("30 lr"), so it means that now. Light radius is still found
  when it is spelled out ("light radius").
- A request that is only one magic or rare item is still read in code (affixes.spot). A longer one ("level me
  to 90 and give me a rare ring with 30 fr, 20 cr and 10 dex") goes to the model, which can now write
  `forge` itself. Each affix stays in the player's words and code matches it to the tables' lines, as before.
  When the request has no magic, rare, blue or yellow word, a model's forge becomes a plain give of the item
  it names, so "give me a shako" cannot turn into a rare cap.
- New command `copy` (the model writes it, the resolver makes one pd2save `item_copy` step per copy): "duplicate
  my shako", "dupe my arach", "2 copies of my amulet in the stash". It goes to the grid the item is in, or the
  inventory for a worn item, unless a place is named. When the request has no copy, duplicate, dupe or clone
  word, a model's copy becomes a give. An item the mercenary wears is not copied from the chat: the chat says
  to drag it off in the Character tab first, as the chat's move does.
- These came off the prompt's "NOT edits" line. Crafted items stay on it.
- The prompt and grammar changed, so the recorded model answers in the dev kit are stale for these requests.

## Release tooling: the tag goes on the commit that was built, and a used version is refused

- build.sh records the full SHA of HEAD next to the installer (`out/BISburg-Setup-<version>.commit`);
  tools/release.py tags exactly that SHA. Before, it tagged "main" at publish time, so when two sessions
  released at once a tag landed on the other session's commit (v0.31.2 and v0.31.3 did; those two releases
  are left as they are).
- A build with uncommitted changes in pd2save/ or localedit/ records no commit, so it cannot be released: its
  installer matches no commit.
- build.sh and release.py both stop when tag v<version> exists in the checkout or on GitHub (`git ls-remote`).
  If GitHub cannot be asked, they stop too, rather than guess.
- release.py creates the tag ref by itself first (`POST git/refs`) and only then the release. GitHub refuses
  a second ref with the same name, so of two releases of one version racing past the check only one is
  published. (A release created with `tag_name` alone would quietly reuse an existing tag.)
- release.py also refuses when the built commit is not on GitHub's main yet, or when that commit's
  `__version__` differs from the installer's: a clear message instead of a tag on the wrong code.
- Not a version bump and no release: nothing in the installed app changes.

## 0.35.0: a "Which one?" click carries the request on for socket fillers, forge bases and runeword bases

- A filler question ("put a perfect in my shako") offers each gem as the same edit with that one fill entry
  swapped for the chosen name, the item pinned, so the click plans the socketing; a Rainbow Facet's rows too.
- A forge base question ("magic charm with 20 life") offers each base as the forge command with that base, so
  the affixes and the character stay.
- "Enigma in a Shako" offers up to 8 bases the runeword's rows take, best first by the base ranking (armour
  before weapons, as for a bare name; a mercenary's request only bases that mercenary can use), each with the
  request. The ranking ignores the character's strength here: the player named a base, so all are shown.
- "Rare charm" still says it can't be rare: the game's tables have no rare charms, so there is no base to offer.

## 0.34.0: an item edited in place is one Changed card, old line to new line

- A plan that perfects, rerolls, corrupts, sockets or fills an item already there shows it once under "Changed":
  its lines in the new order, each differing line's old value struck and its new value marked right after it.
  Before, the item stood in full under New items and again under Removed with its lines hidden, so the old
  values were nowhere.
- Paired in the preview's diff after the move pairing: an item that left and one that came with the same name
  and the same place but other lines. A plain give, remove or move is unchanged. The chat and the Character
  tab's item editor share the block, so both show it.
- Changed lines are matched with difflib; a block of equal length is paired line for line, otherwise the old
  lines come first, then the new. A socket count that changes shows as "1 → 3 sockets".
- Item cards in the Character tab lost the stray list bullets they showed (the chat's list style did not reach
  them).
## 0.33.1: a "Which one?" click keeps the rolls the request chose

- "give me a hellfire with 20 all res and 50 vitality" asks Hellfire Torch or Hellfire Ashes; the button sends
  its command alone, not the player's words, so the plan after the click showed perfect rolls. Each choice's
  command (an item name, a row of one name like Arm of King Leoric's two, or a character) now carries the rolls
  read from the request when the question was raised, as a `set` list like the edit's.
- `set` on give and equip is a field only those buttons write (`commands.PICK_FIELDS`): the model's grammar and
  prompt are unchanged, so the recorded answers stay valid. `check` accepts it and checks its shape.
- The rolls are matched to the chosen item when the click is planned, by the same code as a request with no
  question: out of range, a stat the item lacks, or a plain item chosen (Hellfire Ashes) give the same replies as
  in 0.28.0 and nothing is written.

## 0.33.0: a magic or rare item with named affixes from the chat

- "rare amulet with +2 skills and 20 strength", "give my sorc a magic grand charm with +1 cold skills and 40
  life", "a yellow ammy w/ fcr, life and str in my stash" make that item through the Character tab builder's own
  spec: the affixes are the ones `charview.build_options` offers for that base and quality, the step is the same
  `forge_item` step, and pd2save's forge checks it again. No second way of building items.
- Read in code, like "import": the request must be one magic or rare item with "with" and its affixes; the
  model is not asked, so the prompt and grammar are unchanged and the recorded answers stay valid. Anything
  else in the sentence (two items, a question) leaves it to the model as before.
- Each named affix matches the line that has all its words with the fewest others ("life" is "+X to Life", not
  "Life stolen per hit"). With a number, the smallest tier that reaches it ("20 strength" is +20, not +30);
  without one, the biggest that fits. Rolls are perfect. "+2 skills" and "all skills" are the receiving
  character's class skill levels: PD2 has no +all skills affix on these bases, and the plan line names the
  class line so the player sees it. Bare "res" is all resistances.
- The item level is the highest at which PD2's affix count allows that many affixes and every chosen affix can
  roll (the tab's "Use item level N"), so three affixes on a rare come out at item level 44 or lower with the
  tiers that roll there. Why: the count rule is PD2's (rare 3-6 below 45, 6 from 85; magic needs both affixes
  from 85 on jewellery), and the owner's rule is that a game mechanic is done the game's way or not offered.
- When it can't be made as asked, the chat says why and makes nothing: an affix no roll on that base gives
  (with close lines it can have), a number above the best tier (button: make it with the best), two affixes of
  one group, more prefixes or suffixes than fit, too few or too many affixes for the level the affixes need.
  Where the other quality can make it, a "Make it magic" / "Make it rare" button does. The headline request
  is one of these: +2 class skills on an amulet roll only from item level 90, where a rare has 6 affixes, so
  two named affixes are offered as a magic amulet.
- A rare item's name is picked at random among the names its base allows, once, when the plan is made: the
  plan shows it and Do it writes the same.
- Not done: crafted items from the chat (the card leaves them out; the recipe's fixed lines need their own
  reading), the mercenary as receiver, and a base named by a unique's nickname only when the catalog has it.
## Issue #10 closed (no release): all three of its points had shipped

- The issue's three leftovers each shipped in a release: choosing what goes in sockets (v0.11.0), single
  quests and waypoints (v0.13.0), magic, rare and crafted items with chosen affixes (v0.21.0). Each was
  checked against its release notes, one comment on the issue links each point to its release, and the issue
  was closed as completed.
- The card asked for the owner's OK before closing a public issue; Forge's play approval stood for that OK.


## 0.32.0: a rune moved off the shared stash's counter from the chat

- "move the ber from the shared stash to my inventory" when the Ber is only on the shared stash's rune counter
  (no Ber on the grid) takes one off that counter and puts one Ber Rune in the inventory (or stash or cube, as
  asked): the counter of the stash the character opens in the game, the hardcore one for a hardcore character.
  The other stash is not touched. The plan says "Move 1 Ber Rune from the shared stash's counter (5 -> 4)".
- Grid items still come first: the counter is used only when no item matches on the character or the shared
  stash's grid, the move is to the character's own inventory, stash or cube, and the counter holds at least one.
  Any counted item works the same way (gems, keys, essences), as they share the counter.
- One step (stash_take) lowers the counter and places the item, both files written together, so an item is
  never made without the counter paying for it, nor a counter lowered for an item that did not fit.

## 0.31.5: two copies of one item are asked about only when they differ

- "wear my shako" or "remove my shako" with one Harlequin Crest in the stash and one in the cube asks "Which
  one?" with a button per copy, labelled with where it lies ("(stash)", "(cube)"), when the copies differ in
  anything the player sees on them: their rolls (defense included), sockets and what fills them, ethereal.
  A button wears or deletes exactly that copy. Why: two shakos are not the same item when one rolled 141
  defense and the other 98; picking one silently can put on, or delete, the one the player did not mean.
- Copies that are the same in all of that, only lying in other places, are interchangeable: any one is worn
  or deleted with no question (three Ber Runes, two Stones of Jordan). Before, wear asked about these too.
  Where a copy lies, its durability and its item level do not count as a difference. A line that grows with
  the character's level is shown differently on a character and in the shared stash, so it is compared by
  its place in the list, not its text.
- Before, remove treated every copy of one name as interchangeable and deleted the first found (the stash
  copy), whatever its rolls; wear already asked whenever there were two.
- Unchanged: no question when the request says where ("the shako in my cube"), says both or all, or a
  button was clicked. "remove the shako in my cube" now deletes the cube copy; before, it deleted the stash
  copy when both had the same name.

## 0.31.3 (numbered 0.31.2 on main): perfect, change and corrupt an item in the shared stash from the chat

- "make the shako in the shared stash perfect", "corrupt the soj in the shared stash", "give the shako in the
  shared stash 2 sockets with a ber" change that item where it lies: the shared stash the character opens in
  the game (the hardcore one for a hardcore character), as moving and deleting it already did. Gems, runes and
  jewels for its sockets come from that stash's own items, else new ones.
- The shared stash is searched only when the request says "in/from the shared stash" (or a choice for that
  item was clicked). "max roll shako" with no shako on the character still makes a new one, as before.
- When the request names the shared stash and it holds no such item, the answer says so; it never plans a new
  item instead. Why: a new Harlequin Crest is not what "the shako in the shared stash" asked for.

## 0.31.1: a hardcore mercenary's item taken off into a shared stash tab goes to the hardcore stash

- Taking an item off a hardcore character's mercenary into a shared stash tab (chat or Character tab) writes
  pd2_hc_shared.stash, the stash that character opens in the game, as equip and giving the mercenary an item
  already do since 0.25.0. A softcore character's still goes to pd2_shared.stash. The plan says "hardcore
  shared stash tab N". Why: before, it always went to the softcore stash, where the hardcore character never
  sees it.

## 0.31.0: one skill tree from the chat

- "max my cold tree", "all lightning skills to 20", "max my warcries" set every skill on that one tree (the
  game's skill-tree tab, the skill's SkillPage in SkillDesc.txt). Skills that are not drawn on the tree are
  left alone. "max all my skills" still sets every skill of the class.
- A tree is read only from a word of its name in the request ("cold", "light", "warcry", "offensive"); the
  words around it (skills, spells, tree, my, all) are not its name. A tree is never turned into "every skill":
  when the model writes every skill for a request that names a tree beside "skills", "spells" or "tree", the
  tree wins. Why: setting all three trees when one was asked changes skills the player did not ask for.
- A tree of another class ("max my combat skills" on a Sorceress), an unknown one, or a word that fits two
  trees ("auras" on a Paladin) is asked about, naming the character's trees, with a button for each.
- A skill named alongside the tree keeps its own number: "max my cold tree and 1 in teleport".

## 0.30.4: the model takes a free local port, and a port problem is not called low memory

- Start the model picks its port the way the app picks its page's: 18571, or the next of 10 ports that no
  program listens on and Windows lets BISburg use (Hyper-V, WSL and Docker reserve blocks of ports). Before,
  llama-server always took 18571 and exited at once when that port was taken or reserved.
- When llama-server exits, its log is read first: "couldn't bind" means its port was taken in the meantime,
  so it starts again on the next free port with the same placement. Only other exits step down the
  graphics-card placement. Before, a port failure loaded the 3 GB model twice more and then said to close the
  game for lack of memory, which never helped.
- When none of the 10 ports works, the message names them and gives the same restart / netsh step as the
  app's own page message. llama-server.log then says why and shows no start.

## 0.30.3: "trav" and "chaos" are quests, and an unknown quest name is asked about

- "trav" and "travincal" are The Blackened Temple; "chaos" and "chaos sanctuary" are Terror's End. "do trav
  on hell" finishes that one quest, not every Hell quest.
- Bare "cs" is not added: it already means Charged Strike ("20 points in cs").
- Chaos is also a runeword, so a bare "chaos" is the quest only when the request talks of quests (do, done,
  finish, kill, a difficulty, "quest"): "give me a chaos" is still the runeword.
- When the model names a quest that the request's words do not name, and the request has other words that
  could be a quest's name, the chat asks which quest instead of dropping the quest and finishing every quest
  of the difficulty. Why: finishing every quest is a big change the player did not ask for; a question costs
  one more message. "do quests on nm", "all quests" and requests that name an act still finish every quest.

## 0.30.0: a Hellfire Torch for the class you ask for, or your own

- A new item whose roll picks a class (the game's random-class-skills property: the Hellfire Torch) is made
  for the receiving character's class: "give me a torch" on a paladin gives +Paladin Skill Levels, every time.
  Before, a perfect roll was always the top of the range, the same class whatever the character.
- A class word right before "torch" ("a sorc torch", "a paladin hellfire torch") is the torch's class, and
  the torch goes to the character the request is for. "give my sorc a torch" still goes to the sorceress (the
  class word is not next to "torch"), and "my sorc's torch" / "my sorc torch" stay an item that character has.
- Random or low rolls ("a torch with random rolls") still roll the rest; the class stays the one asked for.
- A torch for the mercenary keeps the forge's own roll unless a class is named: the mercenary has no class
  skills for it to match.
- The plan line names the class ("Make Hellfire Torch (Paladin skills, perfect rolls) ...").

## 0.29.0: two items for weapon set II in one request

- A request that puts two items on weapon set II ("a cta and a spirit shield on my swap") pairs them: the
  first item takes its own hand (a weapon the right, a shield the left) and the next takes the hand left
  free. A runeword that can be a weapon or a shield and has no kind of base named ("a cta and a spirit on
  my swap") is put on last and is made as a shield when a weapon is already there, so it comes out as a
  shield beside the CTA, not as a second sword.
- When the two cannot be held together on set II (two weapons for a character that holds one, a two-handed
  weapon and a shield, two shields), nothing is done and the chat asks which one goes there, with a button
  for each. A button sends the request without the other item, so one click finishes it.
  Why ask and not pick a winner: either guess loses an item the player asked for without saying so, which
  is the bug this fixes. The buttons make the question one click.
- Whether two items fit together is the save library's rule (the game's: two weapons only for a Barbarian,
  or an Assassin with two claws), so a Barbarian's "a grief and a cta on my swap" puts both on set II, one in
  each hand, with no question.
- An item that was on set II before the request is still replaced, as before: only two items of the same
  request are treated as a clash.
