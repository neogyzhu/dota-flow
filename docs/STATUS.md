# Status

Updated 2026-12-12. Patch 7.42a.

## Phase: the owner has reviewed a match with the coach on Windows. Its advice was poor for a carry; the playbook (0007) answers that. Next: the owner tries it again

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
- **Playbook (0007)**: position, stage, ahead or behind, fights and danger areas; only fitting moves can be chosen; every sentence is checked.
  On 12 situations, two answers each, 9B on the Mac: the old version broke a rule in 17 of 24 calls and 21 of 24 plans (towers at 2:30,
  Roshan at 5:40). Now 23 of 24 calls fit the situation, 21 were allowed at the first try, none broke a rule when shown. Plans: 18 of 24 at the first try.
  The rules and the situations were written by the same agent, so this shows the review's mistakes are gone, not that the advice is strong.
  A few rules were corrected after that run (reasons are no longer judged as orders; nothing is called safe when the minimap can't be read).
- Order visible after about 4.3 s in a running match (9B, Mac), 5.0 s before. A rejected answer takes about twice as long.
- Fight recap while dead, gone at respawn. Seen in a full run with the real model and made-up Dota data: the record shows within a second, the
  explanation after 13-18 s on the Mac (it waits 4 s for the fight to end). Early deaths are often shorter than that, so then only the record is seen.
- `./dev learn`: grades calls and finds lessons. Tested with made-up outcomes only; there are no recorded matches yet.
- Hero: named for 45 seconds on the panel and once in the terminal, not after every reading. Ctrl+Alt+N takes the hero selected in Dota (also one
  without a recognised portrait), or steps on when pressed again. Answers still being written for the old hero are dropped. Tested with fakes only.
- **Lane from where the player goes, and a stage before the creeps** (docs/PLAYBOOK.md). The owner's live match: a carry grouped in mid for a level 1 fight was
  told to farm mid until level 6, then to leave top. Rebuilt as situations 13-15, three answers each, 9B on the Mac: the old version planned for the
  wrong lane in 9 of 9 plans, the new one in none. One of nine calls was withheld by a rule. The twelve older situations: 14 of 15 calls fit
  (23 of 24 before); that run was cut short once because the Mac ran out of memory, so most have one answer instead of two.
  Not rerun: the reading part of the evaluation (nothing there changed).
- `./dev check`: 135 tests.

## Not tested: be honest about these

- **On Windows**: setup and start work for the owner. Coaching has not been seen working there. Hotkeys, the new log and the effect
  on Dota's frame rate are unchecked.
- **GSI with the real Dota client**: we have only replayed other people's captures. Finding the Dota folder on Windows is tested with a fake one.
- **Replays and spectating**: spectator data is documented, but we don't know that Dota sends it for replays. That HUD also differs from a player's HUD and we have no picture of it.
- **A whole current-patch match.** We have no such frame with ten heroes. The labelled frames use an older HUD.
- Triggers on real video: deaths, towers falling and health drops are only tested with made-up frames.
- Advice quality has only been read by the agent, not by a strong Dota player. The same goes for the playbook text and for `fits` in the situations.
- Position detection is only tested on made-up line-ups and one still frame. Ctrl+Alt+1 to 5 is untested on Windows.

- The clock before the creeps: we have no picture of it, so we don't know if a minus is printed. Both ways are handled, with made-up readings.
- The lane needs the player's own icon to be found on the minimap. If `RULES` keeps saying "lane not known yet" after 1:00, that is what fails.

## Known weak points

- 4B (8-12 GB cards) still makes bad calls, such as "stand still" or a plan that ignores danger. 9B (16 GB and up) is clearly better but also slips:
  it once had Witch Doctor stunning with Death Ward.
- Facts don't include enemy items or levels, or Roshan's state. Jungle camps, stacks and ward spots aren't known, so ward advice stays general.
- Reasons are weaker than orders: the model sometimes gives a wrong reason for a right call. Plan lines are checked by rules, not for truth.
- A rejected answer costs a second question. Watch the RULES lines: many in a row mean a rule is too strict.
- Heroes with special portraits (arcanas, personas) may not be recognised. The player can pick their own
  hero (`--hero`, Ctrl+Alt+N); unrecognised teammates and enemies still can't be set by hand.
- Speed on the owner's RTX 4070 is unknown. The CALL lines in the log show it ("shown after ... s").
- The live call no longer sees the whole screen, only facts and minimap. Reasons got shorter and a bit weaker. Compare on real matches.
- 4B flips between calls after a big hit ("run back", then "push" 10 s later). 9B didn't in the same test.

## Next up

-1. Owner plays or replays a match as carry again. Every silly call goes into `data/scenarios.json` first, then gets fixed.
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

- 2026-12-12: lane from where the player goes, start stage, no more "avoid your own lane" or "go to base" while healthy, "farm X until Y" is checked.
- 2026-12-12: the owner saw "you are: Troll Warlord" without end and a wrong hero. It means Dota sent no data for the own hero, so the screen was read.
- 2026-12-12: playbook around the model, fight recap, grading of calls, event-driven calls (25 s instead of 6 s), slower panel, situations in the evaluation.
- 2026-12-12: calls shown while still being written, events interrupt routine work, whole-screen picture dropped from calls, 9B default.
- 2026-12-12: GSI next to the screen (0006), four-line scrolling panel, colours, lighter background.
- 2026-12-12: terminal log, debug pictures, bigger window with history, hero can be set by hand, one reading of the hero name is
  now enough, HUD crop widened. Before that: model and vision files were swapped on Windows, fixed.
- 2026-12-11: research, repo harness (rules, skills, hooks), v1.
