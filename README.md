# BISburg — chat editor for Project Diablo 2 single-player characters

Edit your **Project Diablo 2 single-player** characters by typing what you want:

> level 90 and max blessed hammer · give my merc an infinity · make a new level 90 paladin called Hammy and put an enigma on him · min max my gear · corrupt my shako with +1 skills · import critBarb · set the mf on my shako to 40 · give me a griffons with random rolls corrupted with +1 skills · give me a max roll max sockets trang armor · the full tal rasha set · the runes for enigma · 3 of each key · 20 full rejuvs · max gold · a soj on each ring finger · unequip my helm · move my torch to the stash · give everyone 1m gold · give my torch to my barb · 5 more levels

A small AI model runs **offline on your own PC** (downloaded once, about 3 GB) and turns your words into a short list of edits. Items go by the names players use ("shako", "ik armor", "trang gloves"); when a name could be several items, the app shows them and you pick one. Short requests work too: an item's name alone ("shako", "eth 4os cv"), a set by its name ("ik set"), skills by their short names ("max bo and ww"). You see exactly what will change, from what to what, before anything is saved. Nothing is written until you press **Do it**, every change is backed up, and **Undo** puts it back.

The **Character** tab shows the character the way the game does: what it wears, belt, inventory, stash, cube, the shared stash's tabs, the mercenary and the skill tree, with the item pictures read from your own Project Diablo 2 install. Drag items between the grids, onto a slot to put them on or onto the mercenary; click an item for its stats and where it can go; click skills to add points; type new levels, attributes and gold. **Edit item** on a selected item changes its rolls, sockets, ethereal, corruption and (for a corrupted amulet) desecration, and upgrades a unique or set item to its exceptional or elite base as the game's cube recipes do, only to what the game's tables allow for that item; the search box under a grid makes a new item there (for a runeword, type a base beside its name to choose it, like `spirit monarch`), and **Magic, rare or crafted** under it makes one with the prefixes and suffixes you pick (only those the game can roll on that base at that item level, as many as PD2 gives at that level); items can be copied or given to another character; **Move all** and **Delete all** under a grid move or delete every item in it as one change (the Horadric Cube and quest items stay on a Delete all); the mercenary can be hired, levelled and revived (and a dead hardcore character can be revived too); quests and waypoints are set per difficulty, per act, or one quest (with its reward) or waypoint at a time. Press **8** for the game's advanced stats page (resistances, breakpoints, leech, added damage and the rest) in a window you can move around; it follows the changes you have not saved yet. These changes are collected, shown as they would be, and saved together when you press **Do it**.

**Early version.** Expect rough edges and please report them in [Issues](https://github.com/spzz10/bisburg/issues).

## Download

Get the installer from [Releases](https://github.com/spzz10/bisburg/releases) and run it. It installs for your Windows user only (no admin prompt). The installer is not code-signed yet, so Windows may say "Unknown publisher": choose *More info → Run anyway*.

Needs Windows 10/11 and Project Diablo 2 installed. A graphics card with 6 GB of memory or more is recommended (NVIDIA or AMD, through Vulkan); with a smaller card part of the model runs on the processor, and without one all of it: the chat works the same, only slower.

**Updates:** when a new version is out, the app shows **Update now**. It downloads the new installer from this repository's Releases, checks its SHA-256 and installs it over the old one; your model, settings and backups stay. (0.2.0 only shows a notice: install 0.3.0 by hand once.)

## How it works

- The model only fills in commands from a fixed list (level, stats, skills, gold, quests, waypoints, give, equip, remove, corrupt, edit an item, mercenary, min-max, new character; a new character past Normal Act II gets a Horadric Cube, as in the game). A new item has perfect rolls unless you ask for random or low ones; "corrupt my shako with +1 skills" puts that corruption on it. The app does not roll a slam: in the game a slam can also replace the item with a random rare, which the app cannot make, so it asks which corruption you want instead. Code matches item, skill and character names against your game's own tables, and asks when a name is unclear instead of guessing.
- Every request, typed or made by hand in the Character tab, is first tried on a copy of your save folder, so problems (for example "needs strength 50") show up before you confirm.
- No game art is in this repository or the installer: item pictures and skill icons are drawn from your own install and kept in the app's data folder.
- Saving is refused while the game is running. Close the game, save, start it again.
- If Windows blocks writes to your `Save` folder (for example under `Program Files` without administrator rights, or Controlled folder access), BISburg warns you when it opens and tells you how to fix it; read-only save files still preview cleanly, and a write that stops before saving anything keeps your plan waiting so you can fix access and press **Do it** again.
- A save whose file was renamed in Windows (so the name inside it no longer matches) shows a **Name it ...** button that writes the file's name into it, so the game and BISburg open it; renaming or copying a save file and pressing it is a safe way to rename or duplicate a character.
- A character or shared stash that is no longer in the Save folder (deleted or renamed) can be brought back from the copies BISburg kept: such characters are listed under **Not in the Save folder any more**, and **Put back** in their **Backups** writes that one file again; nothing is ever made again without that press.
- BISburg opens the Save folder the game wrote last (an install under `Program Files` can also have a copy in `%LOCALAPPDATA%\VirtualStore`). **Change** under the character list picks another Project Diablo 2 folder, and **Use that one** switches to the install's other Save folder when it has characters too. Each Save folder keeps its own backups.
- The app is a page on `127.0.0.1` that only your own browser can use. Closing the tab stops the app and unloads the model from your graphics card.
- Models: **Qwen3.5 4B** (3 GB download) is the default and works well. With a graphics card of 8 GB or more you can pick **Qwen3.5 9B** instead (5.7 GB) on the first-start screen or later in Settings; on our tests it was about as good, so it is optional.
- **Import from the PD2 armory:** type `import <character name>`, paste a projectdiablo2.com or pd2.tools character link, or use the box under the character list. An online character is copied into a new single-player save: level, stats, skills, gold, worn items, inventory and mercenary (the stash, belt and cube are not in the armory, so an empty Horadric Cube is added to its inventory, or its stash when that is full). It arrives with every quest and waypoint done in all three difficulties; quest reward points the character had already earned are not given twice. The preview lists what was converted and anything that was left out, and nothing is written until you press **Do it**. It never overwrites a character you have.
- Network use: the one-time model download from Hugging Face and a check for new versions on GitHub (can be turned off). An import looks up the one character name you gave at the PD2 armory (api.projectdiablo2.com, or export.exiledagain.org when that does not answer) and at pd2.tools; nothing else is sent.

On the tests behind it, the small model understood about 9 in 10 requests it had never seen; the rest it asked about or got wrong, which is why you always confirm the change first.

## Single player only

It edits the save files on your PC. It cannot touch online characters, which live on PD2's servers, and it never changes the game while it runs. Not affiliated with or endorsed by Project Diablo 2 or Blizzard. Use it at your own risk: keep your own backup of your `Save` folder.

## Credits and licenses

BISburg is GPL-3.0 (see `LICENSE`). It uses the [Qwen3.5](https://huggingface.co/Qwen) models (Apache-2.0), [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) and an embedded Python (PSF license). The page's two typefaces, [Inter](https://github.com/rsms/inter) and [Bricolage Grotesque](https://github.com/ateliertriay/bricolage), are under the SIL Open Font License 1.1 (`localedit/static/fonts`).
