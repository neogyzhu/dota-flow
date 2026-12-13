# Training plan

Written for the owner. Prices are from 2026-12-10 (see RESEARCH.md). Hours and totals are estimates until the first run.

## What training is here

We don't build a model. We take Qwen3.5, which already understands pictures and language, and show it thousands of examples of
"this situation, this good call". That adjusts a small add-on file (a LoRA, roughly 100-300 MB) that ships with the app.

Train **judgement**, not seeing: the app already measures heroes, deaths, towers and numbers almost perfectly. And don't train patch
facts: they change every few weeks and belong in `dotaflow/data/`, where an update is free.

## Learning from thousands of games

The owner's idea: watch, advise, see what happened, review, improve, over thousands of games. It splits into two loops, because a replay
has one limit: **it can't react to advice.** It shows what happened after the move the player made, never after the move we suggested.

**Loop 1: your own matches. Works now.** Every shown call is graded 60 and 150 seconds later (followed? died? last hits, kills, towers), every fight and the match
result are logged. `start.bat learn` compares kinds of calls per position and stage. A difference that is too big to be luck, with at least 30
calls of each side, becomes a line in the coach's instructions. Cost: $0. Limit: about 60 calls a match, so 10-20 matches before the first lesson.
It finds bad habits of the coach; it can't teach brilliance.

**Loop 2: thousands of replays. Not built yet.** Nobody watches them live: a replay file holds every position, item and kill, and a program reads it in seconds to minutes.
1. Download 2,000-3,000 recent matches by very strong players, and read them on your PC or Mac overnight.
2. Cut each into moments and write them in the coach's own fact format, **hiding everything that player could not see**.
3. The coach answers each moment. Compare: what did the strong player do, and did the win chance rise or fall in the next 2 minutes?
4. Good answers and bad answers become pairs. Training on pairs ("this, not that") is called DPO. It is the affordable form of reinforcement
   learning: real trial and error would need bots playing Dota millions of times, as OpenAI Five did, which is out of reach.
5. New version against old on matches neither has seen, judged blind. Ship only if it wins, then repeat.

Step 3 has a trap: strong players also win with bad moves. So compare groups of hundreds of similar moments, never single ones.
What is already learned from replays, without training: the timings, farm, positions and win chance in `data/benchmarks.json`, from 1,714 professional matches.

**Order.** Loop 1 and the situations in `data/scenarios.json` first. Then the replay reader (a few days of work, $0). Then train with the table below.

## Why not commentary

Casters describe what happened; a coach says what to do next. Broadcast audio is also copyrighted, which matters for a product we sell.
Replays are better: they show the situation, what strong players did, and whether it worked.

## Steps

| # | Step | How | Cost (estimate) |
|---|---|---|---|
| 1 | Find the weak spots | Play or demo 20+ matches, rate calls with Ctrl+Alt+G / B | $0 |
| 2 | Get replays | 2,000-3,000 recent matches by very strong players on the current patch, parsed with Clarity or gem-dota | $0-20 storage |
| 3 | Make situations | About 15 moments per match, written in exactly the text format `Match.facts()` uses. **Remove everything the player could not see** | $0, runs on a PC |
| 4 | Draft answers | A much larger open model writes the call and plan. It is also told what the strong team did next and how it turned out | $30-100 (10-25 h of H100) |
| 5 | Filter | Drop answers that contradict the facts, name absent heroes, or led to a loss of ground | $0 |
| 6 | Human check | A strong player (Divine or higher) corrects 500-1,000 examples and writes 200 test answers | $300-800, or your time |
| 7 | Train | LoRA on 15,000-30,000 examples. 4B fits a rented RTX 4090, about 6-12 h per run; 9B needs an H100 | $5-10 per 4B run, $25-50 per 9B run; plan 8-10 runs |
| 8 | Learn from ratings | Use good/bad pairs from real matches to teach preference (DPO) | $20-60 |
| 9 | Prove it | Blind test: strong players pick between old and new on matches never used in training | $100-200 |

**Total: about $100-400 of computing, plus $400-1,000 for strong players' time.** The people cost more than the machines, and they decide
whether the result is any good.

## Rules

- Split by match, never by moment.
- The untrained model with the same knowledge in its prompt is the opponent. If training doesn't beat it blind, don't ship it.
- Check the licence of the model that writes the drafts: some forbid using their answers to train another model.
- Label every example with its patch. Retrain when the game changes a lot; otherwise update `data/`.

## When to start

After step 1. The first evaluation already showed that fixing prompts and facts improved advice more than a bigger model did, and it was free.
Training on top of a bad prompt teaches the wrong lesson.
