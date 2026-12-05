# Decisions

Choices made in the app's behaviour, newest first, with the reason for each.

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
