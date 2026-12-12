---
name: overlay-design
description: "Use when creating or changing anything the player sees: the in-game overlay, its wording, colours, layout, animation, hotkeys, setup screens or the post-match review."
---

# Overlay design

The player is fighting. Every pixel competes with the game, and reading costs attention they need.

## Principles

- **One glance, one action.** The live call is the biggest thing on screen, 12 words at most, starting
  with a verb: "Back off: three missing, no buyback."
- **Four lines (owner's choice).** Line 1 is the plan in one line, line 2 the live call. Both never move. Two
  lines below scroll through the rest: one line at a time, standing still between moves, and back to the
  top when a new call comes. The full panel is behind Ctrl+Alt+C.
- **Calm by default.** Nothing else moves. Never a flash, bounce or sound by default.
- **Colour helps find things (owner's choice).** One meaning each: green our heroes, light red enemies, gold
  items and money, blue times and objectives. Danger is a filled label, never only a colour.
- **Readable over anything.** Text sits on a light-dark panel (62%) and every letter has a shadow. Check it over
  snow, night and a bright fight. At least 10 pt at 1080p; strong contrast for body text.
- **Out of the way.** Click-through always. Never take focus. Never cover the top bar, minimap,
  hero panel, shop or kill feed. The shop opens on the right: compact mode must stay above it.
- **Honest.** Show when the coach is starting, can't see the match or is unsure. Stale advice fades
  and then disappears; it never sits there looking current.

## Wording

- Plain words and the hero names players use. No hype, no blame, no exclamation marks.
- Say what to do and why in one breath. Never "consider", "try to" or "it may be beneficial".
- Colour never carries meaning alone: pair danger colours with a word, for colour-blind players.

## Tokens

Defined once at the top of `overlay.py`. Change them there, not inline.

## How to check

1. Render it without a screen: `./dev shot` writes `overlay.png` over real frames.
2. Look at the picture at actual size. Read it for half a second and look away. What did you keep?
3. Test the longest realistic text, unknown values, and the states: starting, waiting, live, dead, review.
