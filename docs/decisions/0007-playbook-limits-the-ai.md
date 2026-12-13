# 0007 A playbook limits what the AI may say

2026-12-12. Asked for by the owner after watching a Monkey King carry match: the coach sent a laning carry to gank mid, wanted
towers at 7:00 and Roshan at 6:30. Refines 0002, doesn't replace it.

**Decision.** Three layers around the model, all in `playbook.py`:
1. *Before*: code works out position, stage, ahead or behind, nearby fights and dangerous areas, and lists the moves that make sense now.
   The answer format only accepts moves from that list.
2. *During*: the prompt holds the job of this position at this stage (`data/playbook.json`), not general rules for every player.
3. *After*: code checks every sentence against the same situation. A bad answer goes back once with the exact reason. If it is still
   wrong, nothing is shown.

The model still chooses the move and writes every line. "Nothing new to say" is always a choice. Code never writes coaching; when a plan line
breaks a rule, the goal the model picked from the list is shown instead. The only coach-panel text written by code is the record of a fight.

**Timings are measured, not opinions.** Roshan, tower and high-ground limits are the earliest 5% of 1,714 professional matches
(`scripts/benchmarks.py`, `data/benchmarks.json`). The script asks OpenDota about public professional matches and sends nothing about the player. Only
developers run it; the app never does, so 0005 still holds.

**Why.** The old prompt never mentioned position or stage and said "take something now" first, so the model did. A prompt alone makes mistakes
rarer; limiting the choices makes them impossible, and the check covers the free text.

**Cost.** Real exceptions are blocked too, such as a Roshan at 12:00 without a Roshan hero. Professional timings may not fit every rank. A rejected answer
costs a second question, about 5 seconds.
