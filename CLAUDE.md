# Dota Flow

A local AI coach for Dota 2. It watches the screen, works out what is happening, and shows live
tactics, team strategy and a route to winning in a transparent, click-through window at the top
right. It runs on the player's own Windows PC with open models. It will be sold as a subscription.

## Start here

1. Read `docs/STATUS.md`: what works, what is unproven, what is next.
2. Read `docs/ARCHITECTURE.md` before changing modules, prompts, schemas or the threading model.
3. Check `docs/RESEARCH.md` before searching the web; the answer may already be there with a source.
4. Before you finish a session, update `docs/STATUS.md`. Another agent must be able to continue from
   it alone.

Settled decisions are in `docs/decisions/`. Don't reopen one silently. To change one, add a
superseding record and say why.

## What the owner has decided

- Two inputs: Dota's own data feed (GSI) for exact own-hero facts, screenshots for the rest. Each covers for the other (0006).
- The AI makes the calls. No rule-based tips shown as coaching (0002). Rules decide what it may choose from, by position and stage (0007).
- Advice must go well beyond timers and item reminders: tactics, team strategy, routes to winning.
- Runs locally on a Windows gaming PC. The owner develops on a Mac and plays on Windows.

The owner is not an ML engineer. Explain training and model choices in plain words, with costs.

## Commands

```
./dev setup      # Mac/Linux: creates .venv and downloads art (Windows: setup.bat)
./dev check      # format + lint + tests. Run before saying anything is done
./dev test -k x  # some tests
./dev eval       # real model on real frames: reading accuracy + advice quality (needs the model)
./dev eval --scenarios 3   # only the advice rules: situations that went wrong before, 3 times each
./dev learn      # what recorded matches say about the advice
./dev demo PATH  # run the whole coach on a video or a folder of screenshots
start.bat        # Windows: play with the coach
```

## Layout

- `capture.py` frames in. `gsi.py` Dota's data feed. `eyes.py` exact image matching. `state.py` facts, history, events.
- `knowledge.py` + `data/` Dota knowledge. `brain.py` prompts, schemas, model calls.
- `coach.py` threads and timing. `overlay.py` the window. `recorder.py` training data.
- `playbook.py` + `data/playbook.json`: position, stage, allowed moves, and the check on every sentence (0007).
- `recap.py` the fight record shown while dead. `learn.py` grades calls by what happened next.
- `install.py` downloads the runtime and models. All under `dotaflow/`.

## Hard rules

Player safety: these protect users' Steam accounts, and `tests/test_safety.py` enforces them.
- Two inputs only: pixels on the monitor, and what Dota sends us through GSI. We write one file into Dota's folder, our GSI
  settings (0006), and nothing else. Never read Dota's memory, files or network traffic,
  and never inject into or hook its process.
- Never send input to the game: no key presses, clicks, macros or automation.
- Never hide from the game or from anti-cheat. If a feature needs hiding, we don't build it.
- Never look up or profile opponents, especially in the draft.
- Never write "VAC safe" or "undetectable" anywhere. Valve has not approved this product; say so plainly.

Truth: one confident wrong call costs the player's trust.
- Code establishes facts (heroes, deaths, towers, gold). The model judges and explains. Don't ask the
  model for a fact that code can measure, and don't let code write the advice.
- Unknown stays unknown. Pass `unknown` to the model instead of a guess.
- Anything the model names (hero, item) must come from an enum built from the current match.
- Only use what the player can see. Never infer through fog beyond "last seen".
- Dota facts in `data/` come from Valve's patch notes or data feeds, never from memory. Training
  data predates the current patch, yours and the local model's.

Performance: the game comes first.
- The coach must never cost the player a fight. Any work on the Qt thread is under 5 ms.
- Measure before claiming speed, and name the hardware. Numbers from the Mac say nothing about Windows.

Privacy:
- Frames, recordings and advice stay on the machine. Any new network call needs a decision record.

## Definition of done

- A silly call from a real match becomes a situation in `data/scenarios.json` before it is fixed.
- Behaviour is covered by a test and `./dev check` passes.
- Prompt, schema, model or vision changes: run `./dev eval` before and after, and report both.
- Overlay changes: render it and look at the picture.
- Say what was not tested. "Works on Windows" needs a run on Windows; until then say it is untested.

## Working style

- Prefer the smallest change that improves advice in a real match. No abstractions for later.
- Keep modules short and readable. Comments explain why, not what.
- Use the matching skill: `product` (what to build, pricing, scope), `overlay-design` (anything the
  player sees), `research` (facts from outside), `coach-eval` (is the advice good?), `patch-update`
  (a new Dota patch).

## Hooks (automatic)

- After each Python edit: ruff formats and lints the file. Errors come back to you.
- When you stop with uncommitted changes: `./dev check` runs and blocks the stop until it passes
  (gives up after 3 tries and hands back to the owner).
