# Status

Updated 2026-12-12. Patch 7.42a.

## Phase: v1 runs on the owner's Windows PC, but got stuck on "Finding out which hero you play"

## Works (tested on the Mac with the real model)

- Vision on 5 labelled frames: heroes 49/50, deaths 50/50, numbers 75/75, items 21/22 (nothing wrong, one
  hero and one item missing). The missing hero is a Lina with a special portrait; her name is read from the hero panel instead.
- Current-patch screenshots: both sides' towers, our side, minimap hero icon, nothing triggered on menus.
- Full loop on a still frame: start, calls, plan, match review, shutdown. Overlay rendered and looked at.
- Hero name and level on 5 current-patch screenshots, after widening the HUD crop (it cut off the level badge before).
- Live log, debug pictures and history in the window, on the Mac.
- `./dev check`: 55 tests.

## Not tested: be honest about these

- **On Windows**: setup and start work for the owner. Coaching has not been seen working there. Hotkeys, the new log and the effect
  on Dota's frame rate are unchecked.
- **Replays and spectating**: the owner may be using one. That HUD differs from a player's HUD and we have no picture of it.
- **A whole current-patch match.** We have no such frame with ten heroes. The labelled frames use an older HUD.
- Triggers on real video: deaths, towers falling and health drops are only tested with made-up frames.
- Advice quality has only been read by the agent, not by a strong Dota player.

## Known weak points

- 4B (8-12 GB cards) still makes bad calls, such as "stand still" or a plan that ignores danger. 9B (16 GB and up) is clearly better but also slips:
  it once had Witch Doctor stunning with Death Ward.
- Facts don't include enemy items or levels, our cooldowns, teammates' roles, or Roshan's state.
- Heroes with special portraits (arcanas, personas) may not be recognised. The player can pick their own
  hero (`--hero`, Ctrl+Alt+N); unrecognised teammates and enemies still can't be set by hand.
- Mac speed: 4B 5-6 s per call, 9B 8-10 s. Says nothing about a gaming GPU.

## Next up

1. Find out why the owner's PC got stuck. One cause is found and fixed: a special portrait (arcana) on the
   player's own hero blocked coaching forever; one of our labelled frames shows it. **Not confirmed as the owner's case.** Ask for `dotaflow.log`, `debug\1-numbers-and-hero-name.png` and
   whether it was a replay. Suspects: replay HUD, 9B too slow on 12 GB (READ lines show seconds).
2. Label 10 frames from that recording and add them to the evaluation (locally; they contain player names).
3. Fix what that shows. Then a bot match, checking Dota's frame rate with the coach on and off.
4. Better facts: own cooldowns, Roshan and Aegis, enemy items when visible, roles.
5. Pick the other nine heroes by hand when a portrait isn't recognised.
6. Training: see `docs/TRAINING.md`. Not before step 3.

## Open questions

- Does 9B fit beside Dota on the owner's RTX 4070 (12 GB)? Measured need is about 7 GB plus driver overhead, against about 4.4 GB for 4B.
  `auto` picks 4B there; 9B needs `model = "9b"`. Compare Dota's frame rate with both before changing the default.
- Ask Valve in writing whether screen-reading coaches are allowed? (recommended before selling)
- Product name without "Dota".

## Log

- 2026-12-12: terminal log, debug pictures, bigger window with history, hero can be set by hand, one reading of the hero name is
  now enough, HUD crop widened. Before that: model and vision files were swapped on Windows, fixed.
- 2026-12-11: research, repo harness (rules, skills, hooks), v1.
