# Architecture

```
capture.py --frame--> eyes.py --facts--> state.py (Match) --text--> brain.py --JSON--> overlay.py
 screen/video          exact matching      history, events           llama.cpp on        click-through
                                                                     127.0.0.1:8091      window
gsi.py <--Dota's own data--^ (wins where it covers a fact)

                       knowledge.py + data/ --line-ups, items, timers--^      recorder.py saves everything
```

## Threads (`coach.py`)

| Thread | Does | Speed |
|---|---|---|
| `watch` | grabs frames, finds deaths, health, towers, minimap heroes, items; raises triggers; merges Dota's feed | up to 10 per second, capped near half a core |
| `react` | makes a call (every 6 s, or at once on a trigger); reads HUD numbers only while GSI is silent | model slot 1 |
| `think` | asks for the full strategy (every 75 s, after deaths and towers, or on request) | model slot 2 |
| Qt main | draws `coach.view()` five times a second; never waits for the model | |

Triggers: a death, the player's respawn, a tower falling, or losing 30% health in two seconds.

## Two sources, one Match

`gsi.Feed` listens on 127.0.0.1:8092 and keeps the newest `Snapshot`. The `watch` thread merges it (`Match.set_feed`), so only one thread
combines the two sources. Who decides what is in decision 0006. The rules that make them agree:

- GSI wins for what it covers: own hero, numbers, items, cooldowns, clock, own life, own towers. The screen is not asked for those.
- GSI names repair the top bar: a portrait that can't be on that team is dropped, and the only gap is filled.
- An icon is never trusted to change teams: illusions carry other heroes' names. The first claim stands.
- Silence for 12 s (`lose_feed`): cooldowns and own team positions are dropped, not shown as old truth. The HUD reading starts again.
- Spectating: one player is coached, the first one selected. Ctrl+Alt+N changes it.

## How a fact gets in from the screen

- **Heroes**: top-bar portraits against Valve's art. Needs a score above 0.74 and a 0.1 lead, twice in a row.
- **Deaths**: greyed portrait, three looks in a row. Unrecognised heroes still count as alive.
- **Items**: matched across the inventory area, because it moves with ability count.
- **Towers**: green and red squares at known minimap positions; also gives our side and the minimap size. A tower is gone only after
  8 seconds, since heroes cover the icons.
- **Map positions**: icons of drafted heroes only. An enemy not visible is "MISSING n s, last seen near ...".
- **Numbers and own hero**: read by the model from one packed picture. Jumps in the clock must be read twice; the hero name read most often is
  ours, so clicking on others doesn't change it for long. A name outside the match counts only if a portrait is unrecognised. The
  player's own choice (`--hero`, Ctrl+Alt+N) beats all readings.

## How advice gets out

1. The system prompt holds the rules, patch facts and both line-ups with how each hero wins and is beaten. It stays the same during a
   match, so the model server can reuse its work.
2. The question holds the facts, the current plan, recent calls, what just changed and the minimap picture. Not the whole screen: that
   picture cost 1.3 s of a 6.5 s call (Mac, 4B) and the facts cover most of it.
3. **Every answer field is explained in the prompt.** The model never sees the schema; unexplained fields came back as nonsense. A test checks this.
4. Enemies and items are limited to real options. An answer naming a hero from another match is retried once, then dropped.
5. Calls that repeat the last two are not shown. Advice dims after 25 s and disappears after 60 s.
6. The match review may only discuss moments the app recorded (`Match.moments`). With none, there is no review.

## Keeping the delay short

- The answer is streamed. Danger and order are written first and shown at once; reason and teammate follow (`CALL_DONE`).
- Instructions and line-ups come before anything that changes, and each job has its own server slot, so they are read once.
- A death, tower or big hit interrupts a routine call, and a plan once in a row. Answers to events are never interrupted.
- The first call goes before the first plan. They share the graphics card, so a plan running makes calls 2-3 times slower.

## Seeing what it does

`trace.step(source, text)` is the only way to log. The terminal gets one line per step; `dotaflow.log` also gets full questions and
answers. `Match.missing()` says in words why coaching can't start, on the overlay and in the log. `debug/` holds the last pictures
the model was given. Both are overwritten, stay on the PC and are ignored by git (they can show player names).

## Coordinates

Frames are scaled to 1080 high. The HUD is positioned from the screen centre, the minimap from the bottom left. Our own window is
painted over in frames, so the coach doesn't read itself.

## Not supported yet

Minimap on the right, minimap without hero icons, languages other than English hero names, Turbo timings, exclusive fullscreen.
