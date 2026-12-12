# Dota Flow

A local AI coach for Dota 2. It watches your screen and shows live calls, team strategy and a route to winning in a
transparent window at the top right. Everything runs on your PC.

**Read this first:** Valve has not approved this. It only looks at the screen, but Valve has said that applications reading data
from the Dota client during a match can lead to a permanent ban. Try it on a recorded video first. Playing with it is at your own risk.

## Windows

1. Download or clone this folder, then double-click `setup.bat` (about 4-8 GB of downloads, once).
2. Try it safely: `start.bat demo C:\path\to\match.mp4` with a recording of one of your matches.
3. In Dota: Settings, Video, choose **Borderless Window**, and keep the minimap on the left.
4. Double-click `start.bat`, then play. It finds your hero and starts coaching within about 20 seconds.

| Ctrl+Alt+ | |
|---|---|
| N | wrong or missing hero: step to the next one |
| H | hide or show |
| C | compact or full |
| P | new plan now |
| G / B | good call / bad call (becomes training data) |
| Q | quit |

Settings are in `config.toml`. If Dota loses frames, lower `fps` first, then set `model = "2b"`.

## When it looks stuck

The black window behind the game prints every step as it happens. The same text is in `dotaflow.log`, with every question
the model was asked and its answer.

| Line | Means |
|---|---|
| EYES | what was found in the screenshots, summed up every 10 seconds |
| READ | the hero name and numbers the model read, and which hero it thinks you are |
| WAIT | what is missing before coaching can start |
| STATE | something happened: a death, a tower, a big hit, the match is ready |
| CALL / PLAN / REVIEW | why the model was asked, what it said and how long it took |
| ERROR | something failed, with the reason |

The folder `debug` holds the latest pictures the model was given. If the hero name isn't readable in
`debug\1-numbers-and-hero-name.png`, the model can't read it either.

- Tell it your hero: `start.bat run --hero "Crystal Maiden"`, or Ctrl+Alt+N during the match.
- See full questions and answers live: `start.bat run --everything`.
- Check a screenshot: `start.bat calibrate shot.png`.

## Development

See `CLAUDE.md` and `docs/STATUS.md`. On a Mac: `./dev setup`, `./dev check`, `./dev eval`.
