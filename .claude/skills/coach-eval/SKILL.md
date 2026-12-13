---
name: coach-eval
description: "Use when changing prompts, schemas, models, vision or knowledge, when comparing two versions, when preparing training data, or when asked whether the coaching is any good."
---

# Is the advice good?

Fluent is not the same as right. Small models write convincing Dota nonsense, so judge each layer.

## Layer 1: perception (automatic)

`./dev eval` compares heroes, deaths, items and HUD numbers with `dotaflow/data/eval_frames.json`.
A wrong fact is worse than a missing one: count them separately. Any new wrong fact is a regression.

## Layer 2: advice (read it)

`./dev eval` also prints calls and plans. Score every one from 0 to 2 on each line:

| | 0 | 1 | 2 |
|---|---|---|---|
| True | contradicts the facts given | nothing wrong, but vague | every claim matches the facts |
| Right | a strong player would object | defensible | what a strong player would say |
| Specific | fits any match | fits this hero | fits this line-up at this minute |
| Doable | unclear what to do | clear, hard to act on | clear action, right now |

"True" = 0 fails the whole item. Quote the failures; don't average them away.

## Layer 3: does it fit position and minute? (automatic)

`./dev eval --scenarios 3` runs `dotaflow/data/scenarios.json`. Read two numbers: allowed at the first try (how well the prompt works) and
fits the situation (the move is one a good coach would pick). `fits` is our judgement, not a strong player's. "Withheld" means silence; more than
a few means the prompt and the rules disagree. Every silly call from a real match becomes a new situation.

## Common failures to look for

- Names a hero, spell or item that isn't in the match, or gives a spell to the wrong hero.
- Mixes up sides: tells the player to defend an enemy tower.
- Suggests fighting while outnumbered, or farming while the enemy is dead and objectives are open.
- Tells a support to farm, or a carry to ward.
- Uses timings from an old patch. Repeats the last call in other words.
- Win condition ignores the line-up ("farm, group, push" fits everything).

## Comparing versions

Same frames, same settings, run each version twice (answers vary). Change one thing at a time. Judge blind when possible. A
few frames show breakage, not improvement: for "better", use recorded matches and strong players.

## Training data

- Split by match, never by frame: frames from one match in both sets make results look great and mean nothing.
- Hide what the player could not see. Keep replays from different patches labelled.
- A bigger model's answer is a draft label, not truth. Filter with facts, outcomes and human review.
- Always compare against the untrained model with the same knowledge in its prompt. If it doesn't win, don't ship it.
