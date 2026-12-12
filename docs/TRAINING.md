# Training plan

Written for the owner. Prices are from 2026-12-10 (see RESEARCH.md). Hours and totals are estimates until the first run.

## What training is here

We don't build a model. We take Qwen3.5, which already understands pictures and language, and show it thousands of examples of
"this situation, this good call". That adjusts a small add-on file (a LoRA, roughly 100-300 MB) that ships with the app.

Train **judgement**, not seeing: the app already measures heroes, deaths, towers and numbers almost perfectly. And don't train patch
facts: they change every few weeks and belong in `dotaflow/data/`, where an update is free.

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
