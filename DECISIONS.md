# Decisions

Choices made in the app's behaviour, newest first, with the reason for each.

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
