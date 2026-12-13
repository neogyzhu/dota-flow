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
| `react` | makes a call (on news, or every 25 s to ask if anything is worth saying); reads HUD numbers only while GSI is silent | model slot 1 |
| `think` | explains a finished fight, then plans (every 120 s, when stage, position or ahead/behind changes, after towers, or on request) | model slot 2 |
| Qt main | draws `coach.view()` five times a second; never waits for the model | |

Triggers: a death (in laning only if near), the player's respawn, a tower falling, losing 30% health in two seconds, and `playbook.news`: a fight
started, a rune for this position, three enemies missing, more heroes in the lane, the item is affordable, our tower is attacked.

## The playbook around the model (0007)

`watch` calls `playbook.assess(match)` once a second. The `Situation` holds position, stage, ahead or behind, the nearest fight, dangerous places and
`actions`: the only moves the answer format accepts. `Coach.follow_role` throws the plan away when position or lane turn out different.
`playbook.card` puts this position's job into the prompt. `playbook.check` reads every sentence before it is shown and returns reasons; `Brain.checked` sends them back once, then gives up. `RULES` lines in the log show each rejection.

- `{"action": "keep"}`: nothing new. The answer is cut off, and the panel goes back to the job from the plan.
- A call stays at least 8 s (`min_show`), unless health drops.
- While dead no calls are made. `recap.story` is the record (order of deaths, numbers, who was missing, what was ready but unused); the model
  explains it. `view()` drops it the moment the player is alive. After a fight we survive, it scrolls below for 25 s.
- `learn.Grades` looks at each shown call after 60 and 150 s and logs the outcome. `./dev learn` compares kinds of calls over all recorded matches
  and writes `sessions/lessons.json`, which goes into the prompt.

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

1. The system prompt holds the rules, patch facts and both line-ups with how each hero wins and is beaten, then the card for this position and
   stage. The first part stays the same during a match, so the model server can reuse its work.
2. The question holds the facts, the current plan, recent calls, what just changed and the minimap picture. Not the whole screen: that
   picture cost 1.3 s of a 6.5 s call (Mac, 4B) and the facts cover most of it.
3. **Every answer field is explained in the prompt.** The model never sees the schema; unexplained fields came back as nonsense. A test checks this.
4. Moves, goals, enemies and items are limited to real options. An answer that breaks a rule or names a hero from another match is retried
   once with the reason, then dropped.
5. Calls that repeat the last two are not shown. Advice dims after 25 s and disappears after 60 s.
6. The match review may only discuss moments the app recorded (`Match.moments`). With none, there is no review.

## Keeping the delay short

- The answer is streamed. Move, danger and order are written first, checked, and shown at once; the reason follows (`CALL_DONE`).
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
