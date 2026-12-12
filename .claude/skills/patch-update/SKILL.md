---
name: patch-update
description: "Use when Valve releases a Dota 2 patch, a new hero appears, timings or objectives change, the HUD or minimap moves, or the coach's game knowledge looks out of date."
---

# Update for a new patch

1. **Read Valve's notes**, not a summary: `https://www.dota2.com/datafeed/patchnotes?version=<v>&language=english`.
   Check for letter patches too (`patchnoteslist`).
2. **Timers**: update `dotaflow/data/timers.json`: runes, shrine, Tormentor, Roshan, siege waves, day length.
   Set `patch`. Put rules that change strategy in `patch_facts`, as consequences rather than raw numbers.
3. **Heroes**: every hero needs a line in `dotaflow/data/heroes.txt` (a test checks this). Change
   "how it wins / how to beat it" only for real identity changes, not number tweaks. For a new hero, read its abilities
   from the `herodata` feed. Never describe a hero from memory.
4. **Art and constants**: run `setup` again with `--refresh`. Portraits change with reworks, and a changed portrait
   means the hero stops being recognised.
5. **Screen layout**: run `./dev calibrate <current screenshot>` and look at the boxes. If towers moved on the
   minimap, re-measure `TOWERS` and `PLACES` in `eyes.py`.
6. Run `./dev eval` and `./dev check`. Note the patch in `docs/STATUS.md`.
