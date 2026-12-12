# Status

Updated 2026-12-11. Patch 7.42a.

## Phase: v1 built, never yet run on Windows or in a live match

## Works (tested on the Mac with the real model)

- Vision on 5 labelled frames: heroes 50/50, deaths 50/50, numbers 75/75, items 21/22 (one missing, none wrong).
- Current-patch screenshots: both sides' towers, our side, minimap hero icon, nothing triggered on menus.
- Full loop on a still frame: start, calls, plan, match review, shutdown. Overlay rendered and looked at.
- `./dev check`: 46 tests.

## Not tested: be honest about these

- **Anything on Windows**: capture, window position, hotkeys, the CUDA and Vulkan builds, effect on Dota's frame rate.
- **A whole current-patch match.** We have no such frame with ten heroes. The labelled frames use an older HUD.
- Triggers on real video: deaths, towers falling and health drops are only tested with made-up frames.
- Advice quality has only been read by the agent, not by a strong Dota player.

## Known weak points

- 4B (8-12 GB cards) still makes bad calls, such as "stand still" or a plan that ignores danger. 9B (16 GB and up) is clearly better but also slips:
  it once had Witch Doctor stunning with Death Ward.
- Facts don't include enemy items or levels, our cooldowns, teammates' roles, or Roshan's state.
- Heroes with special portraits (arcanas, personas) may not be recognised. There is no manual fix yet.
- Mac speed: 4B 5-6 s per call, 9B 8-10 s. Says nothing about a gaming GPU.

## Next up

1. Owner runs `setup.bat`, then `start.bat demo` on a recorded match. Save the log and a `calibrate` picture.
2. Label 10 frames from that recording and add them to the evaluation (locally; they contain player names).
3. Fix what that shows. Then a bot match, checking Dota's frame rate with the coach on and off.
4. Better facts: own cooldowns, Roshan and Aegis, enemy items when visible, roles.
5. Pick heroes by hand when a portrait isn't recognised.
6. Training: see `docs/TRAINING.md`. Not before step 3.

## Open questions

- Does 9B fit beside Dota on the owner's RTX 4070 (12 GB)? Measured need is about 7 GB plus driver overhead, against about 4.4 GB for 4B.
  `auto` picks 4B there; 9B needs `model = "9b"`. Compare Dota's frame rate with both before changing the default.
- Ask Valve in writing whether screen-reading coaches are allowed? (recommended before selling)
- Product name without "Dota".

## Log

- 2026-12-11: research, repo harness (rules, skills, hooks), v1.
