# Status

Updated 2026-12-12. Patch 7.42a.

## Phase: v1 runs on the owner's Windows PC. Screen and Dota's data feed (GSI) work together on the Mac; next is proving it on Windows

## Works (tested on the Mac with the real model)

- Vision on 5 labelled frames: heroes 49/50, deaths 50/50, numbers 75/75, items 21/22 (nothing wrong, one
  hero and one item missing). The missing hero is a Lina with a special portrait; her name is read from the hero panel instead.
- Current-patch screenshots: both sides' towers, our side, minimap hero icon, nothing triggered on menus.
- Full loop on a still frame: start, calls, plan, match review, shutdown. Overlay rendered and looked at.
- Hero name and level on 5 current-patch screenshots, after widening the HUD crop (it cut off the level badge before).
- Live log and debug pictures, on the Mac.
- GSI: a real captured match payload and real spectator samples parse into correct facts. Full coach with the real model and made-up GSI
  data over HTTP: no HUD reading needed, steady calls, falls back to the screen after silence.
- Small panel with two fixed and two scrolling lines, coloured names. Rendered over a fight and over white. A full repaint takes 1 ms (Mac).
- The plan's `headline` field: first prompt gave bland lines on 4B and 9B, the second one names heroes on all 5 frames (4B only checked).
- Delay on the Mac (M5), average of 5 frames, nothing else running: the order is visible after **2.5 s with 4B, 5.0 s with 9B**. Before:
  about 6.5 s and 9-10 s. While a plan is being written it can be 8 s (4B) or more (9B). Reading accuracy did not change.
- `./dev check`: 92 tests.

## Not tested: be honest about these

- **On Windows**: setup and start work for the owner. Coaching has not been seen working there. Hotkeys, the new log and the effect
  on Dota's frame rate are unchecked.
- **GSI with the real Dota client**: we have only replayed other people's captures. Finding the Dota folder on Windows is tested with a fake one.
- **Replays and spectating**: spectator data is documented, but we don't know that Dota sends it for replays. That HUD also differs from a player's HUD and we have no picture of it.
- **A whole current-patch match.** We have no such frame with ten heroes. The labelled frames use an older HUD.
- Triggers on real video: deaths, towers falling and health drops are only tested with made-up frames.
- Advice quality has only been read by the agent, not by a strong Dota player.

## Known weak points

- 4B (8-12 GB cards) still makes bad calls, such as "stand still" or a plan that ignores danger. 9B (16 GB and up) is clearly better but also slips:
  it once had Witch Doctor stunning with Death Ward.
- Facts don't include enemy items or levels, teammates' roles, or Roshan's state.
- Heroes with special portraits (arcanas, personas) may not be recognised. The player can pick their own
  hero (`--hero`, Ctrl+Alt+N); unrecognised teammates and enemies still can't be set by hand.
- Speed on the owner's RTX 4070 is unknown. The CALL lines in the log show it ("shown after ... s").
- The live call no longer sees the whole screen, only facts and minimap. Reasons got shorter and a bit weaker. Compare on real matches.
- 4B flips between calls after a big hit ("run back", then "push" 10 s later). 9B didn't in the same test.

## Next up

0. Owner pulls, adds `-gamestateintegration`, restarts Dota and starts the coach. The `GSI` lines show if Dota sends data, also in a replay.
   Ask for `dotaflow.log` and `debug\4-dota-data.json`.
1. Find out why the owner's PC got stuck. One cause is found and fixed: a special portrait (arcana) on the
   player's own hero blocked coaching forever; one of our labelled frames shows it. **Not confirmed as the owner's case.** Ask for `dotaflow.log`, `debug\1-numbers-and-hero-name.png` and
   whether it was a replay. Suspects: replay HUD, 9B too slow on 12 GB (READ lines show seconds).
2. Label 10 frames from that recording and add them to the evaluation (locally; they contain player names).
3. Fix what that shows. Then a bot match, checking Dota's frame rate with the coach on and off.
4. Better facts: Roshan and Aegis, enemy items when visible, roles.
5. Pick the other nine heroes by hand when a portrait isn't recognised.
6. Training: see `docs/TRAINING.md`. Not before step 3.

## Open questions

- Does 9B fit beside Dota on the owner's RTX 4070 (12 GB)? Measured need is about 7 GB plus driver overhead, against about 4.4 GB for 4B.
  The default is `9b` for the testing period (owner, 2026-12-12). Go back to `auto` before anyone else installs it, since 9B won't fit
  smaller cards. Compare Dota's frame rate with both.
- Ask Valve in writing whether screen-reading coaches are allowed? (recommended before selling)
- Product name without "Dota".

## Log

- 2026-12-12: calls shown while still being written, events interrupt routine work, whole-screen picture dropped from calls, 9B default.
- 2026-12-12: GSI next to the screen (0006), four-line scrolling panel, colours, lighter background.
- 2026-12-12: terminal log, debug pictures, bigger window with history, hero can be set by hand, one reading of the hero name is
  now enough, HUD crop widened. Before that: model and vision files were swapped on Windows, fixed.
- 2026-12-11: research, repo harness (rules, skills, hooks), v1.
