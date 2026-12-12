# 0006 Game State Integration works next to the screenshots

2026-12-12. Decided by the owner. Supersedes 0001 and adds one exception to 0004 and 0005.

**Decision.** We use both. GSI is Dota's own feature: Dota sends match data to a program on the same PC.

| Fact | Who decides |
|---|---|
| Own hero, numbers, items, cooldowns, buyback, clock, score, our towers | GSI. Without it: the model reads the HUD, matching finds items and towers |
| Line-ups, other heroes' deaths, enemy towers, what a fight looks like | The screen |
| Positions | GSI's minimap list. Without it: icon matching |
| Wrong or unrecognised portraits | Names from GSI repair them |

If GSI is silent for 12 seconds, the screen takes over, and back again when it returns.

**Why.** 0001 assumed GSI mostly covers the own hero. A real capture shows visible heroes on the minimap too (`docs/RESEARCH.md`).
Exact data ends "which hero are you", and the model no longer spends its time reading numbers.

**Limits.**
- We write exactly one file into Dota's folder: `gamestate_integration_dotaflow.cfg`. `start.bat gsi --remove` deletes it.
- The listener is on 127.0.0.1 only and checks a password made on this PC. Nothing is sent anywhere.
- We don't ask for the draft, chat or league blocks, and we never store names or account ids.
- When spectating, Dota sends everything about all ten players. We use the coached player's own data, plus for the others only
  what a spectator sees: name, position, alive or dead.

**Cost.** The player must add `-gamestateintegration` to Dota's launch options. GSI being Valve's feature does not mean Valve
approved this coach. Enemy towers in GSI's minimap are reported as unreliable, so we don't use them.
