# Dota Flow

A local AI coach for Dota 2. It watches your screen and shows live calls, team strategy and a route to winning in a
transparent window at the top right. Everything runs on your PC.

**Read this first:** Valve has not approved this. It looks at the screen and uses Game State Integration, a Dota feature for sending match data to other programs. But Valve has said that applications reading data
from the Dota client during a match can lead to a permanent ban. Try it on a recorded video first. Playing with it is at your own risk.

## Windows

1. Download or clone this folder, then double-click `setup.bat` (about 4-8 GB of downloads, once).
2. Try it safely: `start.bat demo C:\path\to\match.mp4` with a recording of one of your matches.
3. In Dota: Settings, Video, choose **Borderless Window**, and keep the minimap on the left.
4. In Steam: right-click Dota 2, Properties, Launch Options, add `-gamestateintegration`. Restart Dota.
5. Double-click `start.bat`, then play or open a replay.

Step 4 lets Dota tell the coach your exact hero, gold, items and cooldowns. Setup adds one small settings file to Dota for this;
`start.bat gsi --remove` takes it out. Without step 4 the coach reads those numbers from the screen, which is slower.

## The panel

Line 1 is the plan and line 2 is what to do now; they stay put. The two lines below scroll through the reason, what your team
should do, your job, the next fight, what to build and the timers. Green is your team, light red is the enemy, gold is items and money,
blue is times and objectives. A yellow CAREFUL or red DANGER label means you are likely to die soon.

| Ctrl+Alt+ | |
|---|---|
| N | wrong or missing hero: click the right hero in Dota first, then press this. Press again to step to the next one |
| 1 to 5 | your position, if the coach has it wrong (1 carry, 2 mid, 3 offlane, 4 and 5 support) |
| H | hide or show |
| C | small panel or everything at once |
| P | new plan now |
| G / B | good call / bad call (becomes training data) |
| Q | quit |

The coach speaks when something changes, not all the time. While you are dead the panel explains the last fight; it goes away when you respawn.
`start.bat learn` shows what your recorded matches say about the advice, and gives the coach lessons from them.

Settings are in `config.toml`. The model is `9b` by default: the smartest, and about
8 GB of graphics memory. If advice is slow or Dota loses frames, set `model = "4b"` (about twice as fast) and run `setup.bat` again.

## When it looks stuck

The black window behind the game prints every step as it happens. The same text is in `dotaflow.log`, with every question
the model was asked and its answer.

| Line | Means |
|---|---|
| GSI | what Dota itself sends. "nothing from Dota yet" means step 4 above is missing |
| EYES | what was found in the screenshots, summed up every 10 seconds |
| READ | the hero name the model read, printed when it changes. Every reading is in `dotaflow.log`. Only used while Dota sends nothing |
| WAIT | what is missing before coaching can start |
| STATE | something happened: a death, a tower, a big hit, the match is ready |
| RULES | your position and stage, and answers that were sent back, with the reason |
| RECAP / LEARN | the record of a fight; how a call turned out a minute later |
| CALL / PLAN / REVIEW | why the model was asked, what it said and how long it took |
| ERROR | something failed, with the reason |

The folder `debug` holds the latest pictures the model was given, and the newest data from Dota without names or ids. If the hero name isn't readable in
`debug\1-numbers-and-hero-name.png`, the model can't read it either.

- Wrong hero: click the right one in Dota so its name shows at the bottom, wait about 5 seconds, then press Ctrl+Alt+N. The choice holds for that match.
  Or say it at the start: `start.bat run --hero "Crystal Maiden"`. Your position: `--position 1`.
- See full questions and answers live: `start.bat run --everything`.
- Check a screenshot: `start.bat calibrate shot.png`.

## Development

See `CLAUDE.md` and `docs/STATUS.md`. On a Mac: `./dev setup`, `./dev check`, `./dev eval`.
